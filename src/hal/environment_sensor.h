#pragma once

#include <cstdint>

#include "hardware/i2c.h"

#include "cht832x.h"

/**
 * @brief Temperature/humidity sensing, ready to store or transmit
 *
 * Wraps the CHT832X driver with the parts every mode needs: the power-on
 * settling delay, probing the bus, fixed-point conversion, and re-probing after
 * a failed read so an unplugged sensor is noticed rather than read forever.
 *
 * The sensor is treated as optional throughout — initialize() returning false is
 * a normal outcome on a node with nothing wired to the I2C header. Callers
 * decide what that means (SensorMode reports it to its state machine, the duck
 * door node just skips the reading).
 */
class EnvironmentSensor {
public:
    /** @brief A reading in the fixed-point units SensorDataRecord stores */
    struct Sample {
        int16_t temperature_centidegrees = 0;  // 2350 = 23.50 C
        uint16_t humidity_centipercent = 0;    // 6500 = 65.00 %RH
        bool valid = false;
    };

    EnvironmentSensor(i2c_inst_t *i2c, uint sda_pin, uint scl_pin);

    /**
     * @brief Probe the sensor, waiting for it to settle first
     *
     * Safe to call repeatedly: once the sensor has answered this is a no-op, so
     * callers can retry every cycle until one is plugged in.
     *
     * @return true if the sensor responded
     */
    bool initialize();

    /** @return true if the sensor has answered a probe and not failed a read since */
    bool present() const { return present_; }

    /**
     * @brief Read temperature and humidity
     *
     * A failed read clears present(), so the next initialize() re-probes.
     *
     * @return Sample with valid=false if the sensor is absent or the read failed
     */
    Sample read();

    uint sdaPin() const { return sda_pin_; }
    uint sclPin() const { return scl_pin_; }

private:
    CHT832X sensor_;
    uint sda_pin_;
    uint scl_pin_;
    bool present_ = false;

    // Datasheet specifies 1ms max power-up time
    static constexpr uint32_t POWER_ON_SETTLE_MS = 2;
};
