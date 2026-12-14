#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

#include "config_base.h"
#include "hal/flash.h"
#include "hal/logger.h"

/**
 * @brief Curtain configuration stored in flash
 *
 * Persists calibrated travel time across power cycles.
 * Stored at sector-3 from end of flash, backup at sector-4.
 */
struct __attribute__((packed)) CurtainConfiguration {
    uint32_t travel_time_ms;  // Calibrated travel time in milliseconds
    // APPEND new fields here only — see the field rule in config_base.h
};

static_assert(sizeof(ConfigHeader) + sizeof(CurtainConfiguration) <= FLASH_PAGE_SIZE,
              "CurtainConfiguration must fit in one flash page behind its header");

constexpr uint32_t CURTAIN_CONFIG_MAGIC = 0xCAFE5679;
constexpr uint16_t CURTAIN_CONFIG_VERSION = 1;

/** @brief Pre-versioning layout, kept only to migrate already-calibrated nodes */
struct __attribute__((packed)) CurtainConfigurationV1 {
    uint32_t magic;
    uint32_t travel_time_ms;
    uint32_t crc32;
    uint8_t padding[244];
};

static_assert(sizeof(CurtainConfigurationV1) == FLASH_PAGE_SIZE,
              "CurtainConfigurationV1 must match what is already in flash");

constexpr uint32_t CURTAIN_CONFIG_MAGIC_V1 = 0xCAFE5678;

/**
 * @brief Manager for curtain configuration persistence
 */
class CurtainConfigManager : public ConfigurationBase {
public:
    explicit CurtainConfigManager(Flash &flash_hal)
        : ConfigurationBase(flash_hal, flash_hal.getFlashSize() - 3 * FLASH_SECTOR_SIZE),
          logger_("CurtCfg")
    {
    }

    /**
     * @brief Save calibrated travel time to flash
     * @param travel_time_ms Travel time in milliseconds
     * @return true if save successful
     */
    bool saveTravelTime(uint32_t travel_time_ms)
    {
        CurtainConfiguration config = {};
        config.travel_time_ms = travel_time_ms;

        bool result = saveVersioned(CURTAIN_CONFIG_MAGIC, CURTAIN_CONFIG_VERSION, config, true);
        if (result) {
            logger_.info("Saved travel time: %lu ms", travel_time_ms);
        } else {
            logger_.error("Failed to save travel time");
        }
        return result;
    }

    /**
     * @brief Load calibrated travel time from flash
     * @param travel_time_ms Output travel time
     * @return true if valid config found
     */
    bool loadTravelTime(uint32_t &travel_time_ms)
    {
        CurtainConfiguration config = {};
        CurtainConfiguration defaults = {};
        uint16_t stored_version = 0;
        uint8_t raw_page[FLASH_PAGE_SIZE] = {};

        DecodeResult result = loadVersioned(CURTAIN_CONFIG_MAGIC, defaults, config, stored_version,
                                            raw_page);
        if (result == DecodeResult::BadCrc) {
            logger_.warn("Curtain config CRC mismatch");
            return false;
        }

        if (result != DecodeResult::Ok && result != DecodeResult::Truncated) {
            // The same bytes may hold the pre-versioning layout
            CurtainConfigurationV1 stored = {};
            memcpy(&stored, raw_page, sizeof(stored));
            if (stored.magic != CURTAIN_CONFIG_MAGIC_V1 ||
                !verifyCRC(stored, stored.crc32, offsetof(CurtainConfigurationV1, crc32))) {
                logger_.info("No valid curtain config in flash");
                return false;
            }
            config.travel_time_ms = stored.travel_time_ms;
            logger_.info("Migrated curtain config from v1; re-saving in versioned format");
            saveTravelTime(config.travel_time_ms);
        }

        travel_time_ms = config.travel_time_ms;
        logger_.info("Loaded travel time: %lu ms", travel_time_ms);
        return true;
    }

private:
    Logger logger_;
};
