/**
 * @file door_test.cpp
 * @brief Duck door motor board bench bring-up (no LoRa/PMU).
 *
 * Interactive console on the debug UART:
 *   f       drive forward  (IN1 high)
 *   r       drive reverse  (IN2 high)
 *   b       brake
 *   s/space coast (stop)
 *   p       toggle limit polarity (normally-open / normally-closed)
 *   ?       print status
 *
 * While driving, the motor brakes and stops when either limit switch changes
 * state or after MAX_RUN_MS. This works for either switch polarity, so the
 * switches can be checked by pressing them by hand. Each stop logs the run
 * time and peak current.
 *
 * Build: cmake -B build -DHARDWARE_VARIANT=DOORTEST -DBOARD_VERSION=V4
 */
#include <cstdio>

#include "pico/stdlib.h"

#include "board/board_pins.h"
#include "hal/analog_input.h"
#include "hal/dc_motor_driver.h"
#include "hal/limit_switch.h"
#include "hal/logger.h"

namespace {
constexpr uint32_t MAX_RUN_MS = 15000;
constexpr uint32_t BRAKE_HOLD_MS = 100;
constexpr uint32_t STATUS_INTERVAL_RUNNING_MS = 250;
constexpr uint32_t STATUS_INTERVAL_IDLE_MS = 2000;

Logger logger("DOORTEST");

DcMotorDriver motor;
LimitSwitch limit_open;
LimitSwitch limit_closed;
AnalogInput supply_sense;

uint32_t run_started_ms = 0;
uint32_t peak_current_milliamps = 0;

uint32_t nowMs()
{
    return to_ms_since_boot(get_absolute_time());
}

bool isRunning()
{
    return motor.drive() == DcMotorDriver::Drive::Forward ||
           motor.drive() == DcMotorDriver::Drive::Reverse;
}

uint32_t readSupplyMillivolts()
{
    uint64_t pin_millivolts = supply_sense.readMillivolts();
    return static_cast<uint32_t>((pin_millivolts * (Board::DOOR_SUPPLY_DIVIDER_TOP_OHMS +
                                                    Board::DOOR_SUPPLY_DIVIDER_BOTTOM_OHMS)) /
                                 Board::DOOR_SUPPLY_DIVIDER_BOTTOM_OHMS);
}

const char *polarityName(LimitSwitch::Polarity polarity)
{
    return polarity == LimitSwitch::Polarity::NormallyOpen ? "NO" : "NC";
}

void printStatus()
{
    logger.info("%-7s I=%4lumA VM=%5lumV | OPEN pin=%s %s | CLOSED pin=%s %s | polarity=%s",
                DcMotorDriver::driveName(motor.drive()),
                static_cast<unsigned long>(motor.readCurrentMilliamps()),
                static_cast<unsigned long>(readSupplyMillivolts()),
                limit_open.isHigh() ? "HIGH" : "LOW ", limit_open.isActive() ? "ACTIVE" : "idle  ",
                limit_closed.isHigh() ? "HIGH" : "LOW ",
                limit_closed.isActive() ? "ACTIVE" : "idle  ", polarityName(limit_open.polarity()));
}

void startRun(bool forward)
{
    if (forward) {
        motor.forward();
    } else {
        motor.reverse();
    }
    run_started_ms = nowMs();
    peak_current_milliamps = 0;
    logger.info(">>> %s", DcMotorDriver::driveName(motor.drive()));
}

void stopRun(const char *reason)
{
    bool was_running = isRunning();
    motor.brake();
    sleep_ms(BRAKE_HOLD_MS);
    motor.coast();
    if (was_running) {
        logger.info("<<< STOP (%s) after %lums, peak %lumA", reason,
                    static_cast<unsigned long>(nowMs() - run_started_ms),
                    static_cast<unsigned long>(peak_current_milliamps));
    } else {
        logger.info("<<< STOP (%s)", reason);
    }
}

void handleCommand(int character)
{
    switch (character) {
        case 'f':
            startRun(true);
            break;
        case 'r':
            startRun(false);
            break;
        case 'b':
            motor.brake();
            logger.info("BRAKE (send s to coast)");
            break;
        case 's':
        case ' ':
            stopRun("user");
            break;
        case 'p': {
            LimitSwitch::Polarity polarity =
                limit_open.polarity() == LimitSwitch::Polarity::NormallyOpen
                    ? LimitSwitch::Polarity::NormallyClosed
                    : LimitSwitch::Polarity::NormallyOpen;
            limit_open.setPolarity(polarity);
            limit_closed.setPolarity(polarity);
            logger.info("Limit polarity: %s", polarityName(polarity));
            break;
        }
        case '?':
            printStatus();
            break;
        default:
            break;
    }
}
}  // namespace

int main()
{
    stdio_init_all();
    sleep_ms(2000);  // let the UART settle so the first logs are visible

    logger.info("=== DUCK DOOR BRING-UP ===");
    logger.info("IN1=GPIO%u IN2=GPIO%u LIMIT_OPEN=GPIO%u LIMIT_CLOSED=GPIO%u I=GPIO%u VM=GPIO%u",
                Board::PIN_DOOR_IN1, Board::PIN_DOOR_IN2, Board::PIN_DOOR_LIMIT_OPEN,
                Board::PIN_DOOR_LIMIT_CLOSED, Board::PIN_DOOR_CURRENT_SENSE,
                Board::PIN_DOOR_SUPPLY_SENSE);

    if (!motor.initialize(Board::PIN_DOOR_IN1, Board::PIN_DOOR_IN2, Board::PIN_DOOR_CURRENT_SENSE,
                          Board::DOOR_CURRENT_GAIN_MICROAMPS_PER_AMP,
                          Board::DOOR_CURRENT_SENSE_OHMS)) {
        logger.error("Current sense pin has no ADC channel");
    }
    if (!supply_sense.initialize(Board::PIN_DOOR_SUPPLY_SENSE)) {
        logger.error("Supply sense pin has no ADC channel");
    }
    limit_open.initialize(Board::PIN_DOOR_LIMIT_OPEN, LimitSwitch::Polarity::NormallyOpen);
    limit_closed.initialize(Board::PIN_DOOR_LIMIT_CLOSED, LimitSwitch::Polarity::NormallyOpen);

    logger.info("Commands: f=forward r=reverse b=brake s/space=coast p=polarity ?=status");
    printStatus();

    uint32_t last_status_ms = nowMs();
    while (true) {
        uint32_t now_ms = nowMs();

        int character = getchar_timeout_us(0);
        if (character != PICO_ERROR_TIMEOUT) {
            handleCommand(character);
        }

        bool open_changed = limit_open.update(now_ms);
        bool closed_changed = limit_closed.update(now_ms);
        if (open_changed || closed_changed) {
            if (isRunning()) {
                stopRun(open_changed ? "LIMIT_OPEN changed" : "LIMIT_CLOSED changed");
            }
            printStatus();
        }

        if (isRunning()) {
            uint32_t current_milliamps = motor.readCurrentMilliamps();
            if (current_milliamps > peak_current_milliamps) {
                peak_current_milliamps = current_milliamps;
            }
            if (now_ms - run_started_ms >= MAX_RUN_MS) {
                stopRun("timeout");
            }
        }

        uint32_t status_interval_ms =
            isRunning() ? STATUS_INTERVAL_RUNNING_MS : STATUS_INTERVAL_IDLE_MS;
        if (now_ms - last_status_ms >= status_interval_ms) {
            printStatus();
            last_status_ms = now_ms;
        }

        sleep_ms(1);
    }
}
