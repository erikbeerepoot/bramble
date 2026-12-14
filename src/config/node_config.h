#pragma once

#include <stdint.h>

#include <cstddef>

#include "config_base.h"
#include "hal/flash.h"
#include "hal/logger.h"

/**
 * @brief Node configuration data stored in flash
 *
 * High-level abstraction for storing node configuration
 * in the last sector of QSPI flash memory
 */

// Configuration data structure (exactly one flash page)
// NOTE: node_type, capabilities, and variant_name are compile-time constants
// available from getVariantInfo() in main.cpp, so they are not stored here.
struct __attribute__((packed)) NodeConfiguration {
    uint16_t assigned_address;  // Assigned network address
    uint64_t device_id;         // Device unique ID
    uint32_t firmware_version;  // Firmware version at registration
    // APPEND new fields here only — see the field rule in config_base.h.
    // (v1's deprecated registration_time is gone: the migration maps fields
    // explicitly, so dead fields no longer have to be kept to hold an offset.)
};

static_assert(sizeof(ConfigHeader) + sizeof(NodeConfiguration) <= FLASH_PAGE_SIZE,
              "NodeConfiguration must fit in one flash page behind its header");

constexpr uint32_t NODE_CONFIG_MAGIC = 0xBEEF1235;
constexpr uint16_t NODE_CONFIG_VERSION = 1;

/**
 * @brief Pre-versioning layout, kept only to migrate nodes already deployed
 *
 * This one matters most: it holds assigned_address, so failing to migrate it
 * would drop every node off the network until it re-registered.
 */
struct __attribute__((packed)) NodeConfigurationV1 {
    uint32_t magic;
    uint16_t assigned_address;
    uint64_t device_id;
    uint32_t registration_time;  // Always 0; existed only to hold a byte offset
    uint32_t firmware_version;
    uint32_t crc32;
    uint8_t padding[230];
};

static_assert(sizeof(NodeConfigurationV1) == FLASH_PAGE_SIZE,
              "NodeConfigurationV1 must match what is already in flash");

constexpr uint32_t NODE_CONFIG_MAGIC_V1 = 0xBEEF1234;

/**
 * @brief High-level interface for node configuration persistence
 *
 * Manages loading/saving node configuration to QSPI flash
 * Uses the last sector of flash for configuration storage
 */
class NodeConfigManager : public ConfigurationBase {
public:
    explicit NodeConfigManager(Flash &flash_hal);

    /**
     * @brief Check if valid configuration exists in flash
     * @return true if valid configuration found
     */
    bool hasValidConfiguration();

    /**
     * @brief Load configuration from flash
     * @param config Output configuration structure
     * @return true if load successful and valid
     */
    bool loadConfiguration(NodeConfiguration &config);

    /**
     * @brief Save configuration to flash
     * @param config Configuration to save
     * @return true if save successful
     */
    bool saveConfiguration(const NodeConfiguration &config);

    /**
     * @brief Clear configuration from flash
     * @return true if clear successful
     */
    bool clearConfiguration();

    /**
     * @brief Create default configuration
     * @param device_id Device unique ID
     * @param firmware_version Firmware version
     * @return Default configuration structure
     */
    static NodeConfiguration createDefaultConfiguration(uint64_t device_id,
                                                        uint32_t firmware_version);

private:
    Logger logger_;  // Module logger
};