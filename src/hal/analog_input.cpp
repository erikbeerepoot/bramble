#include "analog_input.h"

#include "hardware/adc.h"

bool AnalogInput::initialize(uint8_t gpio)
{
    if (gpio < ADC_BASE_PIN || gpio >= ADC_BASE_PIN + NUM_ADC_CHANNELS - 1) {
        // The last ADC channel is the internal temperature sensor, not a pin
        return false;
    }

    static bool adc_ready = false;
    if (!adc_ready) {
        adc_init();
        adc_ready = true;
    }

    adc_gpio_init(gpio);
    channel_ = static_cast<uint8_t>(gpio - ADC_BASE_PIN);
    initialized_ = true;
    return true;
}

uint32_t AnalogInput::readMillivolts(uint8_t sample_count) const
{
    if (!initialized_) {
        return 0;
    }
    if (sample_count == 0) {
        sample_count = 1;
    }

    adc_select_input(channel_);
    uint32_t total_counts = 0;
    for (uint8_t i = 0; i < sample_count; i++) {
        total_counts += adc_read();
    }

    return (total_counts * REFERENCE_MILLIVOLTS) / (FULL_SCALE_COUNTS * sample_count);
}
