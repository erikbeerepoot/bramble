#include "node_config.h"

#include <cstddef>
#include <cstring>

#include "pico/stdlib.h"

#include "hal/logger.h"
#include "lora/message.h"  // For ADDRESS_UNREGISTERED

NodeConfigManager::NodeConfigManager(Flash &flash_hal)
    : ConfigurationBase(flash_hal, flash_hal.getLastSectorOffset()), logger_("CONFIG")
{
    logger_.debug("Using config offset 0x%08lx", flash_offset_);
}

bool NodeConfigManager::hasValidConfiguration()
{
    NodeConfiguration config;
    return loadConfiguration(config);
}

bool NodeConfigManager::loadConfiguration(NodeConfiguration &config)
{
    NodeConfiguration defaults = {};
    defaults.assigned_address = ADDRESS_UNREGISTERED;
    uint16_t stored_version = 0;
    uint8_t raw_page[FLASH_PAGE_SIZE] = {};

    // loadVersioned already falls back to the backup copy
    DecodeResult result =
        loadVersioned(NODE_CONFIG_MAGIC, defaults, config, stored_version, raw_page);
    if (result == DecodeResult::Ok) {
        logger_.info("Configuration loaded");
        return true;
    }
    if (result == DecodeResult::Truncated) {
        logger_.warn("Config written by newer firmware; ignoring unknown fields");
        return true;
    }
    if (result == DecodeResult::BadCrc) {
        logger_.warn("Configuration CRC verification failed");
        return false;
    }

    // Not the versioned format — the same bytes may hold the v1 layout. Reading
    // it carries assigned_address across the upgrade rather than dropping the
    // node off the network until it re-registers.
    NodeConfigurationV1 stored = {};
    memcpy(&stored, raw_page, sizeof(stored));
    if (stored.magic != NODE_CONFIG_MAGIC_V1 ||
        !ConfigurationBase::verifyCRC(stored, stored.crc32, offsetof(NodeConfigurationV1, crc32))) {
        logger_.warn("No valid configuration in flash");
        return false;
    }

    config = defaults;
    config.assigned_address = stored.assigned_address;
    config.device_id = stored.device_id;
    config.firmware_version = stored.firmware_version;
    logger_.info("Migrated node config from v1 (address %u); re-saving", config.assigned_address);
    saveConfiguration(config);
    return true;
}

bool NodeConfigManager::saveConfiguration(const NodeConfiguration &config)
{
    logger_.info("Saving configuration to flash at offset 0x%08lx", flash_offset_);

    if (!saveVersioned(NODE_CONFIG_MAGIC, NODE_CONFIG_VERSION, config)) {
        logger_.error("Failed to write configuration");
        return false;
    }

    // Verify the save by reading it back
    NodeConfiguration verify_config = {};
    if (!loadConfiguration(verify_config)) {
        logger_.error("Configuration save verification failed");
        return false;
    }

    if (verify_config.device_id != config.device_id ||
        verify_config.assigned_address != config.assigned_address ||
        verify_config.firmware_version != config.firmware_version) {
        logger_.error("Configuration save verification failed - data mismatch");
        return false;
    }

    logger_.info("Configuration saved and verified successfully at offset 0x%08lx", flash_offset_);
    return true;
}

bool NodeConfigManager::clearConfiguration()
{
    logger_.info("Clearing configuration from flash");

    // Use base class clear method
    if (!clearConfig(sizeof(NodeConfiguration))) {
        logger_.error("Failed to clear primary configuration sector");

        // Also try to clear backup sector if it exists
        uint32_t backup_offset = getBackupOffset();
        if (backup_offset != flash_offset_) {
            FlashResult backup_result = flash_.erase(backup_offset, FLASH_SECTOR_SIZE, 3);
            if (backup_result != FlashResult::Success) {
                logger_.error("Failed to clear backup configuration sector: %s",
                              Flash::resultToString(backup_result));
                return false;
            }
            logger_.info("Backup configuration sector cleared");
        }
        return false;
    }

    // Also clear backup sector for complete cleanup
    uint32_t backup_offset = getBackupOffset();
    if (backup_offset != flash_offset_) {
        FlashResult backup_result = flash_.erase(backup_offset, FLASH_SECTOR_SIZE, 1);
        if (backup_result == FlashResult::Success) {
            logger_.debug("Backup configuration sector also cleared");
        }
    }

    logger_.info("Configuration cleared from flash");
    return true;
}

NodeConfiguration NodeConfigManager::createDefaultConfiguration(uint64_t device_id,
                                                                uint32_t firmware_version)
{
    NodeConfiguration config = {};  // Zero-initialize

    config.assigned_address = ADDRESS_UNREGISTERED;  // Will be assigned by hub
    config.device_id = device_id;
    config.firmware_version = firmware_version;

    return config;
}

