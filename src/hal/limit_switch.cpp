#include "limit_switch.h"

#include "pico/stdlib.h"

void LimitSwitch::initialize(uint8_t gpio, Polarity polarity, uint32_t debounce_ms)
{
    gpio_ = gpio;
    polarity_ = polarity;
    debounce_ms_ = debounce_ms;

    gpio_init(gpio_);
    gpio_set_dir(gpio_, GPIO_IN);
    gpio_disable_pulls(gpio_);

    // Start from the current level so the first update() doesn't report a change
    stable_level_ = gpio_get(gpio_);
    last_raw_level_ = stable_level_;
    last_raw_change_ms_ = to_ms_since_boot(get_absolute_time());
}

bool LimitSwitch::update(uint32_t now_ms)
{
    bool raw_level = gpio_get(gpio_);
    if (raw_level != last_raw_level_) {
        last_raw_level_ = raw_level;
        last_raw_change_ms_ = now_ms;
        return false;
    }

    if (raw_level != stable_level_ && (now_ms - last_raw_change_ms_) >= debounce_ms_) {
        stable_level_ = raw_level;
        return true;
    }
    return false;
}

bool LimitSwitch::isActive() const
{
    return polarity_ == Polarity::NormallyOpen ? !stable_level_ : stable_level_;
}
