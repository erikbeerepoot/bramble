#include "duck_door_mode.h"

#include <cstring>

#include "hardware/watchdog.h"

#include "../../main.h"
#include "../board/board_pins.h"
#include "../hal/flash.h"
#include "../hal/logger.h"
#include "../hal/rtc_compat.h"
#include "../led_patterns.h"
#include "../lora/batch_transmitter.h"
#include "../lora/message.h"
#include "../lora/reliable_messenger.h"
#include "../util/time.h"

constexpr uint16_t HUB_ADDRESS = ADDRESS_HUB;
// Short so commands arrive quickly on the bench; the hub delivers queued
// commands only in reply to a heartbeat.
constexpr uint32_t HEARTBEAT_INTERVAL_MS = 15000;
// Supply voltage is only ever sampled when an event is sent, so a door that
// sits still all night reports nothing to chart. Sample on a slow cadence of
// its own — ~280 samples a day is plenty of resolution for a battery curve.
//
// Deliberately NOT a multiple of HEARTBEAT_INTERVAL_MS. At an exact multiple
// every firing lands in the same task_manager_ pass as a heartbeat and goes out
// back-to-back with it, so the node is still transmitting when the hub starts
// its heartbeat response — half-duplex, and the hub never hears the event. A
// BEST_EFFORT event gets one attempt, so that collision drops every sample.
constexpr uint32_t TELEMETRY_INTERVAL_MS = 5 * 60 * 1000 + 7000;
// Duck house temperature. The sensor is optional — a door node without one on
// the I2C header simply reports nothing, so the same firmware runs on every
// door node. Offset from both other cadences for the same reason.
constexpr uint32_t SENSOR_INTERVAL_MS = 5 * 60 * 1000 - 7000;
constexpr uint32_t PMU_CTS_KEEPALIVE_INTERVAL_MS = 10000;
constexpr uint8_t BATTERY_LEVEL_EXTERNAL = 255;

static Logger logger("DOOR");
static Logger pmu_logger("PMU");

void DuckDoorMode::onStart()
{
    logger.info("=== DUCK DOOR MODE ACTIVE ===");

    if (!motor_.initialize(Board::PIN_DOOR_IN1, Board::PIN_DOOR_IN2, Board::PIN_DOOR_CURRENT_SENSE,
                           Board::DOOR_CURRENT_GAIN_MICROAMPS_PER_AMP,
                           Board::DOOR_CURRENT_SENSE_OHMS)) {
        logger.error("Current sense pin has no ADC channel");
    }
    if (!supply_sense_.initialize(Board::PIN_DOOR_SUPPLY_SENSE)) {
        logger.error("Supply sense pin has no ADC channel");
    }

    Flash *flash = new Flash();
    config_manager_ = new DoorConfigManager(*flash);
    config_manager_->load(config_);

    limit_open_.initialize(Board::PIN_DOOR_LIMIT_OPEN, LimitSwitch::Polarity::NormallyOpen);
    limit_closed_.initialize(Board::PIN_DOOR_LIMIT_CLOSED, LimitSwitch::Polarity::NormallyOpen);
    applyConfiguration();

    door_.begin(readInputs());
    logLimits("boot");
    logger.info("Door at boot: %s (%s)", DoorController::stateName(door_.state()),
                DoorController::faultReasonName(door_.faultReason()));

    initializePmu();

    // Orange blinking while waiting for RTC sync, green short blink when operational
    led_pattern_ = std::make_unique<BlinkingPattern>(led_, 255, 165, 0, 250, 250);
    operational_pattern_ = std::make_unique<ShortBlinkPattern>(led_, 0, 255, 0);

    uint64_t device_id = getDeviceId();
    messenger_.sendHeartbeat(HUB_ADDRESS, 0, BATTERY_LEVEL_EXTERNAL, 0, 0, 0, 0, device_id);
    task_manager_.addTask(
        [this, device_id](uint32_t time) {
            // active_sensors tells the hub this node reports readings, which is
            // only true once the optional duck house sensor has been found
            uint8_t active_sensors =
                (sensor_ && sensor_->present()) ? (CAP_TEMPERATURE | CAP_HUMIDITY) : 0;
            messenger_.sendHeartbeat(HUB_ADDRESS, time / 1000, BATTERY_LEVEL_EXTERNAL, 0,
                                     active_sensors, 0, 0, device_id);
        },
        HEARTBEAT_INTERVAL_MS, "Heartbeat");
    task_manager_.addTask([this](uint32_t) { sendDoorEvent(EVENT_DOOR_TELEMETRY); },
                          TELEMETRY_INTERVAL_MS, "Door telemetry");

    // Lazy init on the first read, like SensorMode: the sensor is an optional
    // add-on, and probing a bus with nothing on it at boot just costs time.
    sensor_ = std::make_unique<EnvironmentSensor>(Board::SENSOR_I2C_PORT, Board::PIN_I2C_SDA,
                                                  Board::PIN_I2C_SCL);
    transmitter_ = std::make_unique<BatchTransmitter>(
        messenger_,
        BatchTransmitter::Config{.max_batches_per_cycle = 20, .hub_address = HUB_ADDRESS});
    task_manager_.addTask([this](uint32_t) { readAndSendSensor(); }, SENSOR_INTERVAL_MS,
                          "Duck house sensor");

    sendDoorEvent(EVENT_DOOR_STATUS);
}

void DuckDoorMode::onLoop()
{
    DoorController::Inputs inputs = readInputs();
    bool was_moving = door_.isMoving();
    bool changed = door_.update(to_ms_since_boot(get_absolute_time()), inputs);
    applyMotorCommand(door_.motorCommand());

    if (changed) {
        logger.info("Door %s (%s) travel=%lums peak=%lumA",
                    DoorController::stateName(door_.state()),
                    DoorController::faultReasonName(door_.faultReason()),
                    static_cast<unsigned long>(door_.lastMove().travel_ms),
                    static_cast<unsigned long>(door_.lastMove().peak_current_milliamps));
        // A change while idle means the door was moved by hand
        sendDoorEvent(was_moving ? eventCodeForState(door_.state()) : EVENT_DOOR_STATUS);
    }

    if (pmu_available_ && pmu_client_) {
        pmu_client_->process();
    }
}

DoorController::Inputs DuckDoorMode::readInputs()
{
    uint32_t now_ms = to_ms_since_boot(get_absolute_time());
    bool open_changed = limit_open_.update(now_ms);
    bool closed_changed = limit_closed_.update(now_ms);

    // Door state is only logged when it changes, which hides a limit edge that
    // leaves the state alone — pressing the limit the door already rests on,
    // or either limit re-asserting mid-travel. Log the edges themselves.
    if (open_changed || closed_changed) {
        logLimits("edge");
    }

    DoorController::Inputs inputs;
    inputs.open_limit_active = limit_open_.isActive();
    inputs.closed_limit_active = limit_closed_.isActive();
    // IPROPI reads zero while coasting, so only sample when driving
    if (motor_.drive() == DcMotorDriver::Drive::Forward ||
        motor_.drive() == DcMotorDriver::Drive::Reverse) {
        inputs.current_milliamps = motor_.readCurrentMilliamps();
    }
    return inputs;
}

void DuckDoorMode::logLimits(const char *reason)
{
    // level is the raw debounced pin: with NC limits it reads low at rest and
    // high at the limit, so a disconnected input looks permanently AT_LIMIT
    logger.info("Limits (%s): open=%s(%s) closed=%s(%s) motor=%s", reason,
                limit_open_.isActive() ? "AT_LIMIT" : "clear",
                limit_open_.isHigh() ? "high" : "low",
                limit_closed_.isActive() ? "AT_LIMIT" : "clear",
                limit_closed_.isHigh() ? "high" : "low", DcMotorDriver::driveName(motor_.drive()));
}

void DuckDoorMode::applyMotorCommand(DoorController::MotorCommand command)
{
    bool open_is_forward = config_.open_direction == 0;
    switch (command) {
        case DoorController::MotorCommand::Open:
            if (motor_.drive() !=
                (open_is_forward ? DcMotorDriver::Drive::Forward : DcMotorDriver::Drive::Reverse)) {
                open_is_forward ? motor_.forward() : motor_.reverse();
            }
            break;
        case DoorController::MotorCommand::Close:
            if (motor_.drive() !=
                (open_is_forward ? DcMotorDriver::Drive::Reverse : DcMotorDriver::Drive::Forward)) {
                open_is_forward ? motor_.reverse() : motor_.forward();
            }
            break;
        case DoorController::MotorCommand::Brake:
            if (motor_.drive() != DcMotorDriver::Drive::Brake) {
                motor_.brake();
            }
            break;
        case DoorController::MotorCommand::Coast:
            if (motor_.drive() != DcMotorDriver::Drive::Coast) {
                motor_.coast();
            }
            break;
    }
}

void DuckDoorMode::applyConfiguration()
{
    LimitSwitch::Polarity polarity = config_.limit_polarity == 0
                                         ? LimitSwitch::Polarity::NormallyOpen
                                         : LimitSwitch::Polarity::NormallyClosed;
    limit_open_.setPolarity(polarity);
    limit_closed_.setPolarity(polarity);

    DoorController::Config door_config;
    door_config.travel_timeout_ms = static_cast<uint32_t>(config_.travel_timeout_seconds) * 1000;
    door_config.stall_current_milliamps = config_.stall_current_milliamps;
    door_config.stall_time_ms = config_.stall_time_ms;
    door_config.inrush_blanking_ms = config_.inrush_blanking_ms;
    door_.setConfig(door_config);

    logger.info("Config: limits=%s open=%s timeout=%us stall=%umA/%ums blanking=%ums",
                config_.limit_polarity == 0 ? "NO" : "NC",
                config_.open_direction == 0 ? "forward" : "reverse", config_.travel_timeout_seconds,
                config_.stall_current_milliamps, config_.stall_time_ms, config_.inrush_blanking_ms);
}

void DuckDoorMode::applySetting(uint8_t setting, uint16_t value)
{
    if (door_.isBusy()) {
        logger.warn("Ignoring setting %u while the door is moving", setting);
        return;
    }

    switch (setting) {
        case DOOR_SETTING_LIMIT_POLARITY:
            config_.limit_polarity = value ? 1 : 0;
            break;
        case DOOR_SETTING_OPEN_DIRECTION:
            config_.open_direction = value ? 1 : 0;
            break;
        case DOOR_SETTING_TRAVEL_TIMEOUT_S:
            config_.travel_timeout_seconds = value;
            break;
        case DOOR_SETTING_STALL_CURRENT_MA:
            config_.stall_current_milliamps = value;
            break;
        case DOOR_SETTING_STALL_TIME_MS:
            config_.stall_time_ms = value;
            break;
        case DOOR_SETTING_INRUSH_BLANKING_MS:
            config_.inrush_blanking_ms = value;
            break;
        default:
            logger.warn("Unknown door setting %u", setting);
            return;
    }

    if (config_manager_) {
        config_manager_->save(config_);
    }
    applyConfiguration();

    // Polarity changes what the limits mean, so re-derive the idle state
    door_.begin(readInputs());
    sendDoorEvent(EVENT_DOOR_STATUS);
}

void DuckDoorMode::onModeSpecificUpdate(const UpdateAvailablePayload *payload, uint8_t hub_sequence)
{
    if (static_cast<UpdateType>(payload->update_type) != UpdateType::ACTUATOR_COMMAND) {
        logger.error("Unknown update type %d", payload->update_type);
        onUpdateFailed();
        return;
    }

    const uint8_t *data = payload->payload_data;
    ActuatorPayload actuator;
    actuator.actuator_type = data[0];
    actuator.command = data[1];
    actuator.param_length = data[2];
    memset(actuator.params, 0, sizeof(actuator.params));
    if (actuator.param_length > 0 && actuator.param_length <= sizeof(actuator.params)) {
        memcpy(actuator.params, &data[3], actuator.param_length);
    }

    onActuatorCommand(&actuator);
    onUpdateApplied(hub_sequence);

    // Pull the next queued update now rather than waiting a heartbeat
    sendCheckUpdates();
}

void DuckDoorMode::onActuatorCommand(const ActuatorPayload *payload)
{
    if (!payload || payload->actuator_type != ACTUATOR_DOOR) {
        logger.warn("Unsupported actuator type %d", payload ? payload->actuator_type : -1);
        return;
    }

    uint32_t now_ms = to_ms_since_boot(get_absolute_time());
    DoorController::Inputs inputs = readInputs();

    switch (payload->command) {
        case CMD_TURN_ON:
            logger.info("Command: OPEN");
            door_.requestOpen(now_ms, inputs);
            break;
        case CMD_TURN_OFF:
            logger.info("Command: CLOSE");
            door_.requestClose(now_ms, inputs);
            break;
        case CMD_STOP:
            logger.info("Command: STOP");
            door_.requestStop(now_ms);
            break;
        case CMD_CONFIGURE: {
            if (payload->param_length < 1) {
                logger.error("CONFIGURE without a setting id");
                return;
            }
            // The hub omits the value bytes when the value is 0
            uint16_t value = 0;
            if (payload->param_length >= 3) {
                value = static_cast<uint16_t>(payload->params[1] | (payload->params[2] << 8));
            }
            logger.info("Command: CONFIGURE setting=%u value=%u", payload->params[0], value);
            applySetting(payload->params[0], value);
            return;
        }
        default:
            logger.error("Unknown door command %d", payload->command);
            return;
    }

    applyMotorCommand(door_.motorCommand());
    // Report the resulting state (moving, or already at the requested limit)
    sendDoorEvent(eventCodeForState(door_.state()));
}

void DuckDoorMode::sendDoorEvent(uint16_t event_code)
{
    DoorEventData data = {};
    data.state = static_cast<uint8_t>(door_.state());
    data.fault_reason = static_cast<uint8_t>(door_.faultReason());
    data.travel_ms = door_.lastMove().travel_ms;
    uint32_t peak = door_.lastMove().peak_current_milliamps;
    data.peak_current_milliamps = static_cast<uint16_t>(peak > 0xFFFF ? 0xFFFF : peak);
    uint64_t supply_millivolts =
        (static_cast<uint64_t>(supply_sense_.readMillivolts()) *
         (Board::DOOR_SUPPLY_DIVIDER_TOP_OHMS + Board::DOOR_SUPPLY_DIVIDER_BOTTOM_OHMS)) /
        Board::DOOR_SUPPLY_DIVIDER_BOTTOM_OHMS;
    data.supply_millivolts =
        static_cast<uint16_t>(supply_millivolts > 0xFFFF ? 0xFFFF : supply_millivolts);
    data.limit_polarity = config_.limit_polarity;
    data.open_direction = config_.open_direction;

    // RELIABLE: the hub acks events, and a lost CLOSED or FAULT matters. A lost
    // telemetry sample only leaves a gap in a chart, so it does not get retries.
    DeliveryCriticality criticality = event_code == EVENT_DOOR_TELEMETRY ? BEST_EFFORT : RELIABLE;
    messenger_.sendEvent(HUB_ADDRESS, event_code, reinterpret_cast<const uint8_t *>(&data),
                         sizeof(data), criticality);
}

void DuckDoorMode::readAndSendSensor()
{
    // The hub stores readings against their timestamp, so a reading taken
    // before the RTC syncs would land in 1970.
    uint32_t unix_timestamp = getUnixTimestamp();
    if (unix_timestamp == 0) {
        logger.debug("Skipping sensor read: RTC not synced yet");
        return;
    }

    // Debug, not error: most door nodes have nothing on the I2C header, and
    // this retries every cycle in case one is plugged in later.
    if (!sensor_->initialize()) {
        logger.debug("No sensor on I2C (SDA=%d, SCL=%d)", sensor_->sdaPin(), sensor_->sclPin());
        return;
    }

    EnvironmentSensor::Sample sample = sensor_->read();
    if (!sample.valid) {
        logger.error("Failed to read duck house sensor");
        return;
    }

    logger.info("Duck house: %.2fC, %.2f%%RH (ts=%lu)", sample.temperature_centidegrees / 100.0f,
                sample.humidity_centipercent / 100.0f, static_cast<unsigned long>(unix_timestamp));

    SensorDataRecord record = {.timestamp = unix_timestamp,
                               .temperature = sample.temperature_centidegrees,
                               .humidity = sample.humidity_centipercent,
                               .flags = 0,
                               .transmission_status = RECORD_NOT_TRANSMITTED,
                               .crc16 = 0};

    // One record per batch: the door node is always awake, so there is no
    // backlog to drain and nothing to buffer in flash.
    if (!transmitter_->transmit(&record, 1, [](bool success) {
            if (!success)
                logger.warn("Duck house reading was not acknowledged");
        })) {
        logger.error("Failed to send duck house reading");
    }
}

uint16_t DuckDoorMode::eventCodeForState(DoorController::State state)
{
    switch (state) {
        case DoorController::State::Opening:
            return EVENT_DOOR_OPENING;
        case DoorController::State::Closing:
            return EVENT_DOOR_CLOSING;
        case DoorController::State::Open:
            return EVENT_DOOR_OPENED;
        case DoorController::State::Closed:
            return EVENT_DOOR_CLOSED;
        case DoorController::State::Stopped:
            return EVENT_DOOR_STOPPED;
        case DoorController::State::Fault:
            return EVENT_DOOR_FAULT;
        case DoorController::State::Unknown:
            return EVENT_DOOR_STATUS;
    }
    return EVENT_DOOR_STATUS;
}

void DuckDoorMode::initializePmu()
{
    pmu_client_ =
        new PmuClient(Board::PMU_UART_PORT, Board::PMU_UART_TX_PIN, Board::PMU_UART_RX_PIN, 9600);
    pmu_available_ = pmu_client_->init();
    if (!pmu_available_) {
        logger.warn("PMU client not available - running without RTC backup");
        return;
    }

    // Restore time from the PMU's battery-backed RTC
    pmu_client_->sendWakePreamble();
    pmu_client_->getProtocol().getDateTime([this](bool valid, const PMU::DateTime &datetime) {
        if (!valid) {
            pmu_logger.info("PMU time not valid - waiting for hub sync");
            return;
        }
        datetime_t dt = bramble::util::time::toDatetimeT(datetime);
        if (rtc_set_datetime(&dt)) {
            sleep_us(64);
            Logger::syncSubsecondCounter();
            updateStateMachine();
            switchToOperationalPattern();
            logger.info("RTC synced from PMU");
        }
    });

    // CTS moves the PMU to WAKE_ACTIVE; repeat it so the PMU's awake timeout
    // never expires (same as GreenhouseMode)
    pmu_client_->sendWakePreamble();
    pmu_client_->getProtocol().clearToSend([](bool, PMU::ErrorCode) {});
    task_manager_.addTask(
        [this](uint32_t) {
            pmu_client_->sendWakePreamble();
            pmu_client_->getProtocol().clearToSend([](bool success, PMU::ErrorCode) {
                if (!success) {
                    pmu_logger.error("CTS keepalive failed");
                }
            });
        },
        PMU_CTS_KEEPALIVE_INTERVAL_MS, "PMU CTS keepalive");
}

void DuckDoorMode::onHeartbeatResponse(const HeartbeatResponsePayload *payload)
{
    ApplicationMode::onHeartbeatResponse(payload);

    if (pmu_available_ && pmu_client_ && payload) {
        PMU::DateTime datetime(payload->year % 100, payload->month, payload->day, payload->dotw,
                               payload->hour, payload->min, payload->sec);
        pmu_client_->getProtocol().setDateTime(datetime, [](bool, PMU::ErrorCode) {});
    }

    constexpr uint8_t DATA_FLAGS =
        PENDING_FLAG_SCHEDULE | PENDING_FLAG_WAKE_INTERVAL | PENDING_FLAG_ACTUATOR;
    if (payload && (payload->pending_update_flags & DATA_FLAGS)) {
        sendCheckUpdates();
    }
}

void DuckDoorMode::stopMotorForReset()
{
    motor_.brake();
    sleep_ms(100);
    motor_.coast();
}

void DuckDoorMode::onRebootRequested()
{
    stopMotorForReset();
    if (pmu_available_ && pmu_client_) {
        PMU::Protocol &protocol = pmu_client_->getProtocol();
        protocol.sendCommand(protocol.getNextSequenceNumber(), PMU::Command::SystemReset, nullptr,
                             0);
        sleep_ms(100);
    }
    watchdog_reboot(0, 0, 0);
}

void DuckDoorMode::onFactoryResetRequested()
{
    stopMotorForReset();
    if (pmu_available_ && pmu_client_) {
        PMU::Protocol &protocol = pmu_client_->getProtocol();
        protocol.sendCommand(protocol.getNextSequenceNumber(), PMU::Command::FactoryReset, nullptr,
                             0);
        sleep_ms(100);
    }
    watchdog_reboot(0, 0, 0);
}
