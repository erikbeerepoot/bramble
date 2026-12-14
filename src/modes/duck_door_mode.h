#pragma once

#include <memory>

#include "../config/door_config.h"
#include "../hal/analog_input.h"
#include "../hal/dc_motor_driver.h"
#include "../hal/environment_sensor.h"
#include "../hal/limit_switch.h"
#include "../hal/pmu_client.h"
#include "../lora/batch_transmitter.h"
#include "../util/door_controller.h"
#include "application_mode.h"

/**
 * @brief Duck door node: DRV8251A motor board on J7, two limit switches
 *
 * Open/close/stop and settings arrive as ACTUATOR_DOOR commands, pulled from
 * the hub after each heartbeat. Every door state change is reported with an
 * EVENT_DOOR_* event carrying DoorEventData, and the same payload is sent
 * periodically as EVENT_DOOR_TELEMETRY so supply voltage can be charted between
 * moves.
 *
 * Always awake for now (bench bring-up); battery sleep comes later.
 */
class DuckDoorMode : public ApplicationMode {
public:
    using ApplicationMode::ApplicationMode;

protected:
    void onStart() override;
    void onLoop() override;
    void onActuatorCommand(const ActuatorPayload *payload) override;
    void onModeSpecificUpdate(const UpdateAvailablePayload *payload, uint8_t hub_sequence) override;
    void onHeartbeatResponse(const HeartbeatResponsePayload *payload) override;
    void onRebootRequested() override;
    void onFactoryResetRequested() override;
    bool shouldSleep() const override { return false; }

private:
    DoorController::Inputs readInputs();
    /** @brief Log both limit inputs; door state alone hides limit edges */
    void logLimits(const char *reason);
    void applyMotorCommand(DoorController::MotorCommand command);
    void applyConfiguration();
    void applySetting(uint8_t setting, uint16_t value);
    void sendDoorEvent(uint16_t event_code);
    /** @brief Read the optional duck house sensor and send it to the hub */
    void readAndSendSensor();
    static uint16_t eventCodeForState(DoorController::State state);
    void initializePmu();
    void stopMotorForReset();

    DcMotorDriver motor_;
    LimitSwitch limit_open_;
    LimitSwitch limit_closed_;
    AnalogInput supply_sense_;
    DoorController door_;
    DoorConfiguration config_ = defaultDoorConfiguration();
    DoorConfigManager *config_manager_ = nullptr;
    PmuClient *pmu_client_ = nullptr;
    bool pmu_available_ = false;
    // Optional duck house temperature/humidity sensor on the I2C header
    std::unique_ptr<EnvironmentSensor> sensor_;
    std::unique_ptr<BatchTransmitter> transmitter_;
};
