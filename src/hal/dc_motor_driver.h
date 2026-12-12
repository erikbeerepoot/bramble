#pragma once

#include <cstdint>

#include "analog_input.h"

/**
 * @brief Two-pin (IN1/IN2) brushed DC motor driver, e.g. DRV8251A
 *
 * | IN1 | IN2 | Output                           |
 * |-----|-----|----------------------------------|
 * |  0  |  0  | Coast (driver sleeps)            |
 * |  1  |  0  | Forward                          |
 * |  0  |  1  | Reverse                          |
 * |  1  |  1  | Brake (both low-side FETs on)    |
 *
 * Switching direction always passes through coast so the bridge never
 * jumps straight from forward to reverse.
 *
 * Current is read from the driver's current-mirror output (IPROPI) through a
 * sense resistor. IPROPI reads zero while coasting.
 */
class DcMotorDriver {
public:
    enum class Drive : uint8_t {
        Coast,
        Forward,
        Reverse,
        Brake
    };

    /**
     * @param pin_in1 Driver IN1
     * @param pin_in2 Driver IN2
     * @param pin_current_sense ADC pin on the IPROPI node
     * @param gain_microamps_per_amp IPROPI mirror gain
     * @param sense_ohms IPROPI resistor
     * @return false if the current sense pin has no ADC channel
     */
    bool initialize(uint8_t pin_in1, uint8_t pin_in2, uint8_t pin_current_sense,
                    uint32_t gain_microamps_per_amp, uint32_t sense_ohms);

    void forward();
    void reverse();
    void brake();
    void coast();

    Drive drive() const { return drive_; }

    /**
     * @brief Motor current from IPROPI (only meaningful while driving or braking)
     */
    uint32_t readCurrentMilliamps() const;

    static const char *driveName(Drive drive);

private:
    void setPins(bool in1, bool in2);

    uint8_t pin_in1_ = 0;
    uint8_t pin_in2_ = 0;
    AnalogInput current_sense_;
    uint32_t gain_microamps_per_amp_ = 0;
    uint32_t sense_ohms_ = 0;
    Drive drive_ = Drive::Coast;
    bool initialized_ = false;

    static constexpr uint32_t DIRECTION_CHANGE_DELAY_MS = 50;
};
