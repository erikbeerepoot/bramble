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
    uint8_t limit_polarity;  // 0 = normally-open, 1 = normally-closed
    uint8_t open_direction;  // 0 = open drives forward, 1 = reverse
    uint16_t travel_timeout_seconds;
    uint16_t stall_current_milliamps;
    uint16_t stall_time_ms;
    uint16_t inrush_blanking_ms;
    // APPEND new fields here only — see the field rule in config_base.h
};

static_assert(sizeof(ConfigHeader) + sizeof(DoorConfiguration) <= FLASH_PAGE_SIZE,
              "DoorConfiguration must fit in one flash page behind its header");

constexpr uint32_t DOOR_CONFIG_MAGIC = 0xD00C0002;
constexpr uint16_t DOOR_CONFIG_VERSION = 1;

/**
 * @brief The pre-versioning layout, kept only to migrate nodes already running
 *
 * Deployed door nodes hold this in flash. Reading it once and re-saving in the
 * new format means a firmware update keeps the limit polarity and open
 * direction the door is actually wired for, instead of reverting them.
 */
struct __attribute__((packed)) DoorConfigurationV1 {
    uint32_t magic;
    uint8_t limit_polarity;
    uint8_t open_direction;
    uint16_t travel_timeout_seconds;
    uint16_t stall_current_milliamps;
    uint16_t stall_time_ms;
    uint16_t inrush_blanking_ms;
    uint32_t crc32;
    uint8_t padding[238];
};

static_assert(sizeof(DoorConfigurationV1) == FLASH_PAGE_SIZE,
              "DoorConfigurationV1 must match what is already in flash");

constexpr uint32_t DOOR_CONFIG_MAGIC_V1 = 0xD00C0001;

/**
 * @brief Default settings: normally-open limits, open = forward, 30s travel,
 * stall at 1.3A (below the board's ~1.5A hardware trip) held for 300ms after
 * 500ms of inrush blanking.
 */
inline DoorConfiguration defaultDoorConfiguration()
{
    DoorConfiguration config = {};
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

    bool save(const DoorConfiguration &config)
    {
        bool result = saveVersioned(DOOR_CONFIG_MAGIC, DOOR_CONFIG_VERSION, config, true);
        if (!result) {
            logger_.error("Failed to save door config");
        }
        return result;
    }

    /**
     * @brief Load settings, migrating a pre-versioning config if one is found
     * @return true if a valid saved config was found
     */
    bool load(DoorConfiguration &config)
    {
        DoorConfiguration defaults = defaultDoorConfiguration();
        uint16_t stored_version = 0;
        uint8_t raw_page[FLASH_PAGE_SIZE] = {};

        DecodeResult result =
            loadVersioned(DOOR_CONFIG_MAGIC, defaults, config, stored_version, raw_page);
        switch (result) {
            case DecodeResult::Ok:
                return true;
            case DecodeResult::Truncated:
                logger_.warn("Door config written by newer firmware; ignoring unknown fields");
                return true;
            case DecodeResult::BadCrc:
                logger_.error("Door config failed CRC, using defaults");
                config = defaults;
                return false;
            default:
                break;
        }

        // Not the versioned format — the same bytes may be the v1 layout
        if (migrateV1(raw_page, config)) {
            logger_.info("Migrated door config from v1; re-saving in versioned format");
            save(config);
            return true;
        }

        logger_.info("No valid door config in flash, using defaults");
        config = defaults;
        return false;
    }

private:
    /**
     * @brief Reinterpret a stored page as the v1 layout and carry it forward
     * @return true if the page held a valid v1 config
     */
    static bool migrateV1(const uint8_t (&raw_page)[FLASH_PAGE_SIZE], DoorConfiguration &config)
    {
        DoorConfigurationV1 stored = {};
        memcpy(&stored, raw_page, sizeof(stored));
        if (stored.magic != DOOR_CONFIG_MAGIC_V1 ||
            !verifyCRC(stored, stored.crc32, offsetof(DoorConfigurationV1, crc32))) {
            return false;
        }

        config.limit_polarity = stored.limit_polarity;
        config.open_direction = stored.open_direction;
        config.travel_timeout_seconds = stored.travel_timeout_seconds;
        config.stall_current_milliamps = stored.stall_current_milliamps;
        config.stall_time_ms = stored.stall_time_ms;
        config.inrush_blanking_ms = stored.inrush_blanking_ms;
        return true;
    }

    Logger logger_;
};
