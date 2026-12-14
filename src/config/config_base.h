#pragma once

#include <cstddef>
#include <cstdint>
#include <cstring>

#include "../hal/flash.h"

/**
 * @brief Header written in front of every versioned configuration payload
 *
 * Exists so that adding a field to a config struct is a non-event. `length`
 * records how many payload bytes were actually written, and the loader copies
 * min(length, sizeof(payload)) into a defaulted struct: an older config keeps
 * every field it had and newly added fields take their defaults, instead of
 * failing a whole-struct CRC and resetting the node.
 *
 * Before this existed, `crc32` sat mid-struct and any new field shifted its
 * offset, so a firmware update silently reverted the node to defaults. The
 * workaround was to never change the layout — see the deprecated-but-retained
 * `registration_time` fields, kept purely to hold a byte offset in place.
 */
struct __attribute__((packed)) ConfigHeader {
    uint32_t magic;    // Identifies the payload type
    uint16_t version;  // Payload layout version (informational; length drives parsing)
    uint16_t length;   // Payload bytes written
    uint32_t crc32;    // CRC32 over the first `length` payload bytes
};

static_assert(sizeof(ConfigHeader) == 12, "ConfigHeader must stay 12 bytes");

/**
 * @brief The one rule that keeps versioned configs compatible
 *
 * Fields may only be APPENDED to a payload. Never reorder, resize or remove
 * one: the loader maps stored bytes onto the struct positionally, so a moved
 * field reads as garbage with a perfectly valid CRC. To drop a field, leave it
 * in place as `reserved_*` and stop reading it.
 */

/**
 * @brief Base class for flash-based configuration management
 *
 * Provides common CRC32 calculation and flash operations for configuration
 * classes, reducing code duplication between NodeConfig and HubConfig.
 */
class ConfigurationBase {
protected:
    Flash &flash_;
    uint32_t flash_offset_;

    /**
     * @brief CRC32 lookup table (shared between all config classes)
     */
    static const uint32_t crc32_table[256];

public:
    ConfigurationBase(Flash &flash, uint32_t offset) : flash_(flash), flash_offset_(offset) {}

    virtual ~ConfigurationBase() = default;

    /**
     * @brief Calculate CRC32 for data buffer
     * @param data Data buffer
     * @param length Length of data
     * @return CRC32 checksum
     */
    static uint32_t calculateCRC32(const uint8_t *data, size_t length);

    /**
     * @brief Template method for calculating CRC32 of a structure
     * @tparam T Structure type
     * @param structure Structure to calculate CRC for (excluding CRC field)
     * @param crc_offset Offset of CRC field in structure
     * @return CRC32 checksum
     */
    template <typename T>
    static uint32_t calculateStructCRC(const T &structure, size_t crc_offset)
    {
        return calculateCRC32(reinterpret_cast<const uint8_t *>(&structure), crc_offset);
    }

    /**
     * @brief Verify CRC32 of a structure
     * @tparam T Structure type with a crc32 field
     * @param structure Structure to verify
     * @param crc_offset Offset of CRC field in structure
     * @return true if CRC is valid
     */
    template <typename T>
    static bool verifyCRC(const T &structure, uint32_t stored_crc, size_t crc_offset)
    {
        uint32_t calculated = calculateStructCRC(structure, crc_offset);
        return calculated == stored_crc;
    }

    /** @brief Outcome of decoding a stored configuration page */
    enum class DecodeResult : uint8_t {
        Ok,           // Payload valid; every stored field was applied
        Truncated,    // Written by newer firmware; trailing unknown fields ignored
        BadMagic,     // Not this payload type (blank flash, or a legacy layout)
        BadCrc,       // Corrupt
        ShortBuffer,  // Stored page smaller than its own header claims
    };

    /**
     * @brief Decode a versioned configuration page — hardware-free and pure
     *
     * Kept free of flash access so the version/length/CRC handling can be
     * tested directly, which is the part that must not be wrong.
     *
     * @param buffer Bytes read from flash (header followed by payload)
     * @param buffer_length Bytes available in buffer
     * @param magic Expected payload magic
     * @param defaults Value for fields the stored payload does not reach
     * @param out Receives the decoded payload (untouched unless Ok/Truncated)
     * @param stored_version Receives the stored layout version, when valid
     */
    template <typename Payload>
    static DecodeResult decodeVersioned(const uint8_t *buffer, size_t buffer_length, uint32_t magic,
                                        const Payload &defaults, Payload &out,
                                        uint16_t &stored_version)
    {
        if (buffer == nullptr || buffer_length < sizeof(ConfigHeader)) {
            return DecodeResult::ShortBuffer;
        }

        ConfigHeader header = {};
        memcpy(&header, buffer, sizeof(header));
        if (header.magic != magic) {
            return DecodeResult::BadMagic;
        }
        if (sizeof(ConfigHeader) + header.length > buffer_length) {
            return DecodeResult::ShortBuffer;
        }

        const uint8_t *payload = buffer + sizeof(ConfigHeader);
        if (calculateCRC32(payload, header.length) != header.crc32) {
            return DecodeResult::BadCrc;
        }

        // Start from defaults so fields beyond the stored length keep them
        out = defaults;
        size_t copy_length =
            header.length < sizeof(Payload) ? header.length : sizeof(Payload);
        memcpy(&out, payload, copy_length);
        stored_version = header.version;

        return header.length > sizeof(Payload) ? DecodeResult::Truncated : DecodeResult::Ok;
    }

    /**
     * @brief Save a payload behind a ConfigHeader
     * @return true if written to flash (or its backup)
     */
    template <typename Payload>
    bool saveVersioned(uint32_t magic, uint16_t version, const Payload &payload,
                       bool use_backup = true)
    {
        static_assert(sizeof(ConfigHeader) + sizeof(Payload) <= FLASH_PAGE_SIZE,
                      "Versioned config must fit in one flash page");

        uint8_t page[FLASH_PAGE_SIZE] = {};
        ConfigHeader header = {};
        header.magic = magic;
        header.version = version;
        header.length = static_cast<uint16_t>(sizeof(Payload));
        header.crc32 = calculateCRC32(reinterpret_cast<const uint8_t *>(&payload), sizeof(Payload));

        memcpy(page, &header, sizeof(header));
        memcpy(page + sizeof(header), &payload, sizeof(payload));

        return saveConfig(page, sizeof(page), use_backup);
    }

    /**
     * @brief Read and decode a payload, falling back to the backup copy
     *
     * @param raw_page Receives the bytes read, so a caller that gets BadMagic
     *                 can try to parse a legacy layout from the same bytes
     *                 rather than reading flash twice
     */
    template <typename Payload>
    DecodeResult loadVersioned(uint32_t magic, const Payload &defaults, Payload &out,
                               uint16_t &stored_version, uint8_t (&raw_page)[FLASH_PAGE_SIZE])
    {
        if (flash_.read(flash_offset_, raw_page, FLASH_PAGE_SIZE) != FlashResult::Success) {
            return DecodeResult::ShortBuffer;
        }

        DecodeResult result =
            decodeVersioned(raw_page, FLASH_PAGE_SIZE, magic, defaults, out, stored_version);
        if (result == DecodeResult::Ok || result == DecodeResult::Truncated) {
            return result;
        }

        // The primary copy is unusable — the backup may still hold a good one
        uint8_t backup_page[FLASH_PAGE_SIZE] = {};
        if (flash_.read(getBackupOffset(), backup_page, FLASH_PAGE_SIZE) == FlashResult::Success) {
            uint16_t backup_version = 0;
            Payload backup_payload = defaults;
            DecodeResult backup_result = decodeVersioned(backup_page, FLASH_PAGE_SIZE, magic,
                                                         defaults, backup_payload, backup_version);
            if (backup_result == DecodeResult::Ok || backup_result == DecodeResult::Truncated) {
                out = backup_payload;
                stored_version = backup_version;
                return backup_result;
            }
        }

        return result;
    }

    /**
     * @brief Get backup configuration offset
     * @param sector_offset Sectors from end of flash for backup
     * @return Backup offset in flash
     */
    uint32_t getBackupOffset(uint32_t sector_offset = 2) const
    {
        return flash_.getFlashSize() - (sector_offset * FLASH_SECTOR_SIZE);
    }

    /**
     * @brief Template method for saving configuration with retry and backup
     * @tparam T Configuration structure type
     * @param config Configuration to save
     * @param size Size of configuration
     * @param use_backup Whether to attempt backup save on failure
     * @return true if save successful
     */
    template <typename T>
    bool saveConfig(const T &config, size_t size, bool use_backup = true)
    {
        // Erase with retry
        FlashResult result = flash_.erase(
            flash_offset_, ((size + FLASH_SECTOR_SIZE - 1) / FLASH_SECTOR_SIZE) * FLASH_SECTOR_SIZE,
            3);
        if (result != FlashResult::Success) {
            if (use_backup) {
                return saveConfigToBackup(config, size);
            }
            return false;
        }

        // Write with retry
        result = flash_.write(flash_offset_, reinterpret_cast<const uint8_t *>(&config), size, 3);
        if (result != FlashResult::Success) {
            if (use_backup) {
                return saveConfigToBackup(config, size);
            }
            return false;
        }

        return true;
    }

    /**
     * @brief Template method for loading configuration with backup recovery
     * @tparam T Configuration structure type
     * @param config Configuration to load into
     * @param size Size of configuration
     * @param use_backup Whether to attempt backup recovery on failure
     * @return true if load successful
     */
    template <typename T>
    bool loadConfig(T &config, size_t size, bool use_backup = true)
    {
        FlashResult result = flash_.read(flash_offset_, reinterpret_cast<uint8_t *>(&config), size);
        if (result != FlashResult::Success) {
            if (use_backup) {
                return loadConfigFromBackup(config, size);
            }
            return false;
        }
        return true;
    }

    /**
     * @brief Clear configuration by erasing flash sector
     * @return true if clear successful
     */
    bool clearConfig(size_t size)
    {
        size_t erase_size =
            ((size + FLASH_SECTOR_SIZE - 1) / FLASH_SECTOR_SIZE) * FLASH_SECTOR_SIZE;
        return flash_.erase(flash_offset_, erase_size, 3) == FlashResult::Success;
    }

private:
    template <typename T>
    bool saveConfigToBackup(const T &config, size_t size)
    {
        uint32_t backup_offset = getBackupOffset();
        FlashResult result = flash_.erase(
            backup_offset, ((size + FLASH_SECTOR_SIZE - 1) / FLASH_SECTOR_SIZE) * FLASH_SECTOR_SIZE,
            2);
        if (result != FlashResult::Success)
            return false;

        result = flash_.write(backup_offset, reinterpret_cast<const uint8_t *>(&config), size, 2);
        return result == FlashResult::Success;
    }

    template <typename T>
    bool loadConfigFromBackup(T &config, size_t size)
    {
        uint32_t backup_offset = getBackupOffset();
        FlashResult result = flash_.read(backup_offset, reinterpret_cast<uint8_t *>(&config), size);
        return result == FlashResult::Success;
    }
};