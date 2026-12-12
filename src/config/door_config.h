#pragma once

#include <cstddef>
#include <cstdint>

#include "config_base.h"
#include "hal/flash.h"
#include "hal/logger.h"

/**
 * @brief Duck door settings stored in flash
 *
 * Shares the variant-specific config sector with CurtainConfiguration (a node
 * runs one variant, and the magic tells them apart). Backup at the next sector.
 */
struct __attribute__((packed)) DoorConfiguration {
    uint32_t magic;          // Validation marker (DOOR_CONFIG_MAGIC)
    uint8_t limit_polarity;  // 0 = normally-open, 1 = normally-closed
    uint8_t open_direction;  // 0 = open drives forward, 1 = reverse
    uint16_t travel_timeout_seconds;
    uint16_t stall_current_milliamps;
    uint16_t stall_time_ms;
    uint16_t inrush_blanking_ms;
    uint32_t crc32;        // CRC32 of fields above
    uint8_t padding[238];  // Pad to 256 bytes (1 flash page)
};

static_assert(sizeof(DoorConfiguration) == FLASH_PAGE_SIZE,
              "DoorConfiguration must be exactly one flash page");

constexpr uint32_t DOOR_CONFIG_MAGIC = 0xD00C0001;

/**
 * @brief Default settings: normally-open limits, open = forward, 30s travel,
 * stall at 1.3A (below the board's ~1.5A hardware trip) held for 300ms after
 * 500ms of inrush blanking.
 */
inline DoorConfiguration defaultDoorConfiguration()
{
    DoorConfiguration config = {};
    config.magic = DOOR_CONFIG_MAGIC;
    config.limit_polarity = 0;
    config.open_direction = 0;
    config.travel_timeout_seconds = 30;
    config.stall_current_milliamps = 1300;
    config.stall_time_ms = 300;
    config.inrush_blanking_ms = 500;
    return config;
}

/**
 * @brief Manager for duck door configuration persistence
 */
class DoorConfigManager : public ConfigurationBase {
public:
    explicit DoorConfigManager(Flash &flash_hal)
        : ConfigurationBase(flash_hal, flash_hal.getFlashSize() - 3 * FLASH_SECTOR_SIZE),
          logger_("DoorCfg")
    {
    }

    bool save(DoorConfiguration config)
    {
        config.magic = DOOR_CONFIG_MAGIC;
        config.crc32 = calculateStructCRC(config, offsetof(DoorConfiguration, crc32));
        bool result = saveConfig(config, sizeof(config), true);
        if (!result) {
            logger_.error("Failed to save door config");
        }
        return result;
    }

    /**
     * @brief Load settings, falling back to defaults
     * @return true if a valid saved config was found
     */
    bool load(DoorConfiguration &config)
    {
        DoorConfiguration stored = {};
        if (loadConfig(stored, sizeof(stored), true) && stored.magic == DOOR_CONFIG_MAGIC &&
            verifyCRC(stored, stored.crc32, offsetof(DoorConfiguration, crc32))) {
            config = stored;
            return true;
        }
        logger_.info("No valid door config in flash, using defaults");
        config = defaultDoorConfiguration();
        return false;
    }

private:
    Logger logger_;
};
