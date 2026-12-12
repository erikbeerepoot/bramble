#pragma once

#include <cstdint>

/**
 * @brief Debounced limit switch input with an external pull-up, switch to GND
 *
 * Normally-open: contact closes at the limit, so the pin reads LOW when active.
 * Normally-closed: contact opens at the limit, so the pin reads HIGH when active.
 * NC is preferred because a broken wire then reads as "at limit".
 */
class LimitSwitch {
public:
    enum class Polarity : uint8_t {
        NormallyOpen,
        NormallyClosed
    };

    /**
     * @param gpio Input pin (internal pulls disabled; the board provides the pull-up)
     * @param polarity Switch contact type
     * @param debounce_ms Time the raw level must be stable before it is accepted
     */
    void initialize(uint8_t gpio, Polarity polarity, uint32_t debounce_ms = 20);

    void setPolarity(Polarity polarity) { polarity_ = polarity; }
    Polarity polarity() const { return polarity_; }

    /**
     * @brief Sample the pin; call regularly from the main loop
     * @param now_ms Current time in milliseconds
     * @return true if the debounced level changed on this call
     */
    bool update(uint32_t now_ms);

    /** @brief Debounced level of the pin */
    bool isHigh() const { return stable_level_; }

    /** @brief Debounced "at limit", applying the polarity */
    bool isActive() const;

private:
    uint8_t gpio_ = 0;
    Polarity polarity_ = Polarity::NormallyOpen;
    uint32_t debounce_ms_ = 0;
    bool stable_level_ = true;
    bool last_raw_level_ = true;
    uint32_t last_raw_change_ms_ = 0;
};
