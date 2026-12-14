#include "environment_sensor.h"

#include "pico/stdlib.h"

#include "logger.h"

static Logger logger("ENVSENSOR");

EnvironmentSensor::EnvironmentSensor(i2c_inst_t *i2c, uint sda_pin, uint scl_pin)
    : sensor_(i2c, sda_pin, scl_pin), sda_pin_(sda_pin), scl_pin_(scl_pin)
{
}

bool EnvironmentSensor::initialize()
{
    if (present_) {
        return true;
    }

    logger.debug("Waiting for sensor power-on stabilization...");
    sleep_ms(POWER_ON_SETTLE_MS);

    present_ = sensor_.init();
    if (present_) {
        logger.debug("CHT832X initialized (SDA=%d, SCL=%d)", sda_pin_, scl_pin_);
    }
    return present_;
}

EnvironmentSensor::Sample EnvironmentSensor::read()
{
    Sample sample;
    if (!present_) {
        return sample;
    }

    CHT832X::Reading reading = sensor_.read();
    if (!reading.valid) {
        // Re-probe next cycle rather than reading a sensor that may be gone
        present_ = false;
        return sample;
    }

    sample.temperature_centidegrees = static_cast<int16_t>(reading.temperature * 100.0f);
    sample.humidity_centipercent = static_cast<uint16_t>(reading.humidity * 100.0f);
    sample.valid = true;
    return sample;
}
