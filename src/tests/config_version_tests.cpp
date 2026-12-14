#include "config_version_tests.h"

#include <cstring>

#include "config/config_base.h"

namespace {
using DecodeResult = ConfigurationBase::DecodeResult;

constexpr uint32_t TEST_MAGIC = 0xABCD0001;

// Stands in for a config payload as it exists today
struct __attribute__((packed)) PayloadV1 {
    uint8_t flag;
    uint16_t threshold;
};

// ...and the same payload after someone appends a field, which is the whole
// point of the scheme: old stored bytes must still load.
struct __attribute__((packed)) PayloadV2 {
    uint8_t flag;
    uint16_t threshold;
    uint32_t added_later;
};

PayloadV2 defaultsV2()
{
    PayloadV2 defaults = {};
    defaults.flag = 9;
    defaults.threshold = 999;
    defaults.added_later = 4242;
    return defaults;
}

/** Build a stored page the way saveVersioned() would */
template <typename Payload>
void writePage(uint8_t (&page)[FLASH_PAGE_SIZE], const Payload &payload, uint32_t magic,
               uint16_t version)
{
    memset(page, 0xFF, FLASH_PAGE_SIZE);
    ConfigHeader header = {};
    header.magic = magic;
    header.version = version;
    header.length = static_cast<uint16_t>(sizeof(Payload));
    header.crc32 = ConfigurationBase::calculateCRC32(reinterpret_cast<const uint8_t *>(&payload),
                                                     sizeof(Payload));
    memcpy(page, &header, sizeof(header));
    memcpy(page + sizeof(header), &payload, sizeof(payload));
}

bool testRoundTrip()
{
    PayloadV2 written = {};
    written.flag = 1;
    written.threshold = 1300;
    written.added_later = 7;

    uint8_t page[FLASH_PAGE_SIZE];
    writePage(page, written, TEST_MAGIC, 2);

    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC,
                                                             defaultsV2(), read, version);
    TEST_ASSERT(result == DecodeResult::Ok);
    TEST_ASSERT_EQUAL(2, version);
    TEST_ASSERT_EQUAL(1, read.flag);
    TEST_ASSERT_EQUAL(1300, read.threshold);
    TEST_ASSERT_EQUAL(7, read.added_later);
    return true;
}

/**
 * The regression this scheme exists for: a config saved before a field was
 * appended must keep its stored fields, with the new field defaulted — not
 * fail validation and reset the node.
 */
bool testOlderPayloadKeepsFieldsAndDefaultsTheRest()
{
    PayloadV1 written = {};
    written.flag = 1;
    written.threshold = 1300;

    uint8_t page[FLASH_PAGE_SIZE];
    writePage(page, written, TEST_MAGIC, 1);

    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC,
                                                             defaultsV2(), read, version);
    TEST_ASSERT(result == DecodeResult::Ok);
    TEST_ASSERT_EQUAL(1, version);
    TEST_ASSERT_EQUAL(1, read.flag);          // preserved
    TEST_ASSERT_EQUAL(1300, read.threshold);  // preserved
    TEST_ASSERT_EQUAL(4242, read.added_later);  // defaulted, not garbage
    return true;
}

/** A page written by newer firmware loads, minus the fields we do not know */
bool testNewerPayloadIsTruncatedNotRejected()
{
    PayloadV2 written = {};
    written.flag = 3;
    written.threshold = 77;
    written.added_later = 5;

    uint8_t page[FLASH_PAGE_SIZE];
    writePage(page, written, TEST_MAGIC, 2);

    PayloadV1 read = {};
    uint16_t version = 0;
    PayloadV1 defaults = {};
    DecodeResult result =
        ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC, defaults, read, version);
    TEST_ASSERT(result == DecodeResult::Truncated);
    TEST_ASSERT_EQUAL(3, read.flag);
    TEST_ASSERT_EQUAL(77, read.threshold);
    return true;
}

bool testWrongMagicRejected()
{
    PayloadV2 written = defaultsV2();
    uint8_t page[FLASH_PAGE_SIZE];
    writePage(page, written, 0x12345678, 1);

    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC,
                                                             defaultsV2(), read, version);
    TEST_ASSERT(result == DecodeResult::BadMagic);
    return true;
}

bool testCorruptPayloadRejected()
{
    PayloadV2 written = defaultsV2();
    uint8_t page[FLASH_PAGE_SIZE];
    writePage(page, written, TEST_MAGIC, 1);
    page[sizeof(ConfigHeader)] ^= 0xFF;  // flip a payload bit, leave the CRC

    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC,
                                                             defaultsV2(), read, version);
    TEST_ASSERT(result == DecodeResult::BadCrc);
    return true;
}

/** Blank flash reads as 0xFF everywhere and must simply not match */
bool testErasedFlashRejected()
{
    uint8_t page[FLASH_PAGE_SIZE];
    memset(page, 0xFF, sizeof(page));

    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC,
                                                             defaultsV2(), read, version);
    TEST_ASSERT(result == DecodeResult::BadMagic);
    return true;
}

/** A header claiming more payload than the buffer holds must not over-read */
bool testOverlongLengthRejected()
{
    uint8_t page[FLASH_PAGE_SIZE];
    memset(page, 0, sizeof(page));
    ConfigHeader header = {};
    header.magic = TEST_MAGIC;
    header.version = 1;
    header.length = FLASH_PAGE_SIZE;  // header + this cannot fit
    memcpy(page, &header, sizeof(header));

    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(page), TEST_MAGIC,
                                                             defaultsV2(), read, version);
    TEST_ASSERT(result == DecodeResult::ShortBuffer);
    return true;
}

bool testShortBufferRejected()
{
    uint8_t page[FLASH_PAGE_SIZE] = {};
    PayloadV2 read = {};
    uint16_t version = 0;
    DecodeResult result = ConfigurationBase::decodeVersioned(page, sizeof(ConfigHeader) - 1,
                                                             TEST_MAGIC, defaultsV2(), read,
                                                             version);
    TEST_ASSERT(result == DecodeResult::ShortBuffer);
    return true;
}
}  // namespace

const TestCase config_version_test_suite[] = {
    {"Round-trips a payload", testRoundTrip},
    {"Older payload keeps fields, defaults the rest", testOlderPayloadKeepsFieldsAndDefaultsTheRest},
    {"Newer payload truncates, not rejects", testNewerPayloadIsTruncatedNotRejected},
    {"Wrong magic rejected", testWrongMagicRejected},
    {"Corrupt payload rejected", testCorruptPayloadRejected},
    {"Erased flash rejected", testErasedFlashRejected},
    {"Overlong length rejected", testOverlongLengthRejected},
    {"Short buffer rejected", testShortBufferRejected},
};

const size_t config_version_test_suite_size =
    sizeof(config_version_test_suite) / sizeof(config_version_test_suite[0]);
