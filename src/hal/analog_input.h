#pragma once

#include <cstdint>

/**
 * @brief Single ADC-capable GPIO read as millivolts
 *
 * The ADC reference is the 3V3 rail. Reads are blocking (a few µs per sample).
 */
class AnalogInput {
public:
    static constexpr uint32_t REFERENCE_MILLIVOLTS = 3300;
    static constexpr uint32_t FULL_SCALE_COUNTS = 4096;  // 12-bit

    /**
     * @brief Configure the pin for analog use (disables digital input and pulls)
     * @param gpio ADC-capable GPIO
     * @return false if the GPIO has no ADC channel
     */
    bool initialize(uint8_t gpio);

    /**
     * @brief Read the pin voltage, averaged over several samples
     * @param sample_count Number of samples to average (minimum 1)
     * @return Voltage in millivolts, or 0 if not initialized
     */
    uint32_t readMillivolts(uint8_t sample_count = 8) const;

private:
    uint8_t channel_ = 0;
    bool initialized_ = false;
};
