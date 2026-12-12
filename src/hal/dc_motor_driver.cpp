#include "dc_motor_driver.h"

#include "pico/stdlib.h"

bool DcMotorDriver::initialize(uint8_t pin_in1, uint8_t pin_in2, uint8_t pin_current_sense,
                               uint32_t gain_microamps_per_amp, uint32_t sense_ohms)
{
    pin_in1_ = pin_in1;
    pin_in2_ = pin_in2;
    gain_microamps_per_amp_ = gain_microamps_per_amp;
    sense_ohms_ = sense_ohms;

    // Drive both inputs low before enabling the outputs so the motor never twitches
    gpio_init(pin_in1_);
    gpio_init(pin_in2_);
    gpio_put(pin_in1_, false);
    gpio_put(pin_in2_, false);
    gpio_set_dir(pin_in1_, GPIO_OUT);
    gpio_set_dir(pin_in2_, GPIO_OUT);
    drive_ = Drive::Coast;

    initialized_ = current_sense_.initialize(pin_current_sense);
    return initialized_;
}

void DcMotorDriver::forward()
{
    if (drive_ == Drive::Reverse) {
        coast();
        sleep_ms(DIRECTION_CHANGE_DELAY_MS);
    }
    setPins(true, false);
    drive_ = Drive::Forward;
}

void DcMotorDriver::reverse()
{
    if (drive_ == Drive::Forward) {
        coast();
        sleep_ms(DIRECTION_CHANGE_DELAY_MS);
    }
    setPins(false, true);
    drive_ = Drive::Reverse;
}

void DcMotorDriver::brake()
{
    setPins(true, true);
    drive_ = Drive::Brake;
}

void DcMotorDriver::coast()
{
    setPins(false, false);
    drive_ = Drive::Coast;
}

uint32_t DcMotorDriver::readCurrentMilliamps() const
{
    if (!initialized_ || gain_microamps_per_amp_ == 0 || sense_ohms_ == 0) {
        return 0;
    }
    // I = V / (gain x R); with V in mV and gain in µA/A this gives mA
    uint64_t millivolts = current_sense_.readMillivolts();
    return static_cast<uint32_t>((millivolts * 1000000ULL) /
                                 (static_cast<uint64_t>(gain_microamps_per_amp_) * sense_ohms_));
}

const char *DcMotorDriver::driveName(Drive drive)
{
    switch (drive) {
        case Drive::Coast:
            return "COAST";
        case Drive::Forward:
            return "FORWARD";
        case Drive::Reverse:
            return "REVERSE";
        case Drive::Brake:
            return "BRAKE";
    }
    return "?";
}

void DcMotorDriver::setPins(bool in1, bool in2)
{
    gpio_put(pin_in1_, in1);
    gpio_put(pin_in2_, in2);
}
