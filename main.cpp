/**
 * @file main.cpp
 * @brief Unified entry point for all Bramble hardware variants
 *
 * Creates the appropriate mode based on compile-time hardware configuration.
 */

#include <cstdio>
#include <cstring>
#include <functional>

#include "pico/stdlib.h"
#include "pico/unique_id.h"

#if LIB_PICO_STDIO_USB
#include "pico/stdio_usb.h"
#endif

#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/spi.h"
#include "hardware/structs/iobank0.h"
#include "hardware/timer.h"
#include "hardware/watchdog.h"

// HAL includes
#include "hal/flash.h"
#include "hal/logger.h"
#include "hal/neopixel.h"

// LoRa includes
#include "lora/address_manager.h"
#include "lora/hub_router.h"
#include "lora/message.h"
#include "lora/network_stats.h"
#include "lora/radio_interface.h"
#include "lora/reliable_messenger.h"
#ifdef RADIO_SX1262
#include "lora/sx1262.h"
#else
#include "lora/sx1276.h"
#endif

// Utility includes
#include "util/format.h"

// Configuration includes
#include "config/hub_config.h"
#include "config/node_config.h"
#include "version.h"

// Common mode includes
#include "modes/hub_mode.h"

// Mode includes based on hardware variant
#ifdef HARDWARE_CONTROLLER
#include "modes/controller_mode.h"
#elif HARDWARE_IRRIGATION
#include "modes/irrigation_mode.h"
#elif HARDWARE_SENSOR
#include "modes/sensor_mode.h"
#elif HARDWARE_GREENHOUSE
#include "modes/greenhouse_mode.h"
#elif HARDWARE_DUCK_DOOR
#include "modes/duck_door_mode.h"
#else
#include "modes/application_mode.h"
#endif

#if defined(BOARD_V4) || defined(BOARD_V5)
#include "board/board_pins.h"
#ifdef BOARD_V4
#include "hal/bitbang_spi_device.h"
#else
#include "hal/spi_device.h"
#endif

// V4/V5: shared RP2350B layout — pins come from Board:: namespace.
// V4 uses bit-bang SPI (MOSI/SCK swapped on PCB); V5 uses hardware SPI1.
constexpr uint PIN_MISO = Board::LORA_PIN_MISO;
constexpr uint PIN_MOSI = Board::LORA_PIN_MOSI;
constexpr uint PIN_SCK = Board::LORA_PIN_SCK;
constexpr uint PIN_CS = Board::LORA_PIN_CS;
constexpr uint PIN_RST = Board::LORA_PIN_RST;
constexpr uint PIN_DIO1 = Board::LORA_PIN_DIO1;
constexpr uint PIN_BUSY = Board::LORA_PIN_BUSY;
constexpr uint PIN_NEOPIXEL = Board::PIN_NEOPIXEL;
constexpr uint PIN_A0 = Board::PIN_A0;
constexpr uint PIN_A1 = Board::PIN_A1;

#else  // V3
#include "hal/spi_device.h"

// Hardware configuration - Bramble board v3
static auto SPI_PORT = spi1;   // SPI1 for LoRa module
constexpr uint PIN_MISO = 8;   // SPI1 RX
constexpr uint PIN_SCK = 14;   // SPI1 SCK
constexpr uint PIN_MOSI = 15;  // SPI1 TX
constexpr uint PIN_CS = 16;    // GPIO as chip select
constexpr uint PIN_RST = 17;   // Reset pin
#ifdef RADIO_SX1262
constexpr uint PIN_DIO1 = 22;  // DIO1 interrupt pin (SX1262)
constexpr uint PIN_BUSY = 23;  // BUSY pin (SX1262)
#else
constexpr uint PIN_DIO0 = 21;  // DIO0 interrupt pin (SX1276 / RFM95W)
#endif
constexpr uint PIN_NEOPIXEL = 4;

// Controller input pins (Adafruit Feather RP2040)
constexpr uint PIN_A0 = 26;  // A0 analog/digital input
constexpr uint PIN_A1 = 27;  // A1 analog/digital input
#endif  // BOARD_V4 / BOARD_V5

// Demo mode configuration is set by CMake
// Debug UART: printf goes to GPIO12 (VALVE_3) via CMakeLists.txt config

/**
 * @brief Node configuration info for registration
 */
struct VariantInfo {
    uint8_t node_type;
    uint8_t capabilities;
    const char *variant_name;
};

/**
 * @brief Get variant info based on hardware variant
 * @return VariantInfo with type, capabilities, and name
 */
inline VariantInfo getVariantInfo()
{
#ifdef HARDWARE_IRRIGATION
    return {NODE_TYPE_HYBRID, CAP_VALVE_CONTROL | CAP_SOIL_MOISTURE, "Irrigation Node"};
#elif HARDWARE_SENSOR
    return {NODE_TYPE_SENSOR, CAP_TEMPERATURE | CAP_HUMIDITY, "Sensor Node"};
#elif HARDWARE_CONTROLLER
    return {NODE_TYPE_CONTROLLER, CAP_CONTROLLER | CAP_SCHEDULING, "Controller"};
#elif HARDWARE_GREENHOUSE
    return {NODE_TYPE_ACTUATOR, CAP_VALVE_CONTROL | CAP_TEMPERATURE | CAP_HUMIDITY,
            "Greenhouse Node"};
#elif HARDWARE_DUCK_DOOR
    return {NODE_TYPE_DOOR, 0, "Duck Door Node"};
#else
    return {NODE_TYPE_SENSOR, 0, "Generic Node"};
#endif
}

// Forward declarations
bool initializeHardware(RadioInterface &lora, NeoPixel &led);
uint64_t getDeviceId();
bool attemptRegistration(ReliableMessenger &messenger, RadioInterface &lora,
                         NodeConfigManager &config_manager, uint64_t device_id);

/**
 * @brief Build the reregistration callback used by all modes.
 *
 * Resets the messenger to the unregistered address and resends a registration
 * request to the hub. Invoked when the hub signals PENDING_FLAG_REREGISTER.
 */
inline std::function<void()> makeReregistrationCallback(ReliableMessenger &messenger,
                                                        uint64_t device_id,
                                                        const VariantInfo &variant)
{
    return [&messenger, device_id, variant]() {
        printf("Re-registering with hub...\n");
        messenger.setNodeAddress(ADDRESS_UNREGISTERED);
        messenger.sendRegistrationRequest(ADDRESS_HUB, device_id, variant.node_type,
                                          variant.capabilities, BRAMBLE_FIRMWARE_VERSION,
                                          variant.variant_name);
    };
}

/**
 * @brief Main entry point
 *
 * Initializes hardware and starts the appropriate mode based on
 * compile-time configuration and role.
 */
int main()
{
    // Initialize stdio (UART configured via CMakeLists.txt)
    stdio_init_all();

#if LIB_PICO_STDIO_USB
    // Hub uses USB CDC for debug output — wait for host to connect
    // so startup logs aren't lost. Times out after 3s if no host.
    for (int i = 0; i < 30 && !stdio_usb_connected(); i++) {
        sleep_ms(100);
    }
#endif

    // Create main logger
    Logger log("Main");

    log.info("==== Bramble Network Device ====");
    log.info("Firmware version: v%d.%d.%d", BRAMBLE_VERSION_MAJOR, BRAMBLE_VERSION_MINOR,
             BRAMBLE_VERSION_BUILD);

// Determine role from build configuration
#if defined(DEFAULT_IS_HUB) && DEFAULT_IS_HUB
    constexpr bool is_hub = true;
#else
    constexpr bool is_hub = false;
#endif

#ifdef HARDWARE_CONTROLLER
    log.info("Hardware variant: CONTROLLER");
#elif HARDWARE_IRRIGATION_AC
    log.info("Hardware variant: IRRIGATION_AC (AC SSR valves)");
#elif HARDWARE_IRRIGATION
    log.info("Hardware variant: IRRIGATION");
#elif HARDWARE_SENSOR
    log.info("Hardware variant: SENSOR");
#elif HARDWARE_GREENHOUSE
    log.info("Hardware variant: GREENHOUSE");
#elif HARDWARE_DUCK_DOOR
    log.info("Hardware variant: DUCK_DOOR");
#else
    log.info("Hardware variant: GENERIC");
#endif

    log.info("Network role: %s", is_hub ? "HUB" : "NODE");

    // Initialize hardware
    NeoPixel led(PIN_NEOPIXEL, 1);

    // Show role with initial LED color
    if (is_hub) {
        led.setPixel(0, 0, 0, 255);  // Blue for hub
        led.show();
    } else {
        led.setPixel(0, 0, 255, 0);  // Green for node
        led.show();
    }

    // Initialize LoRa radio
#ifdef RADIO_SX1262
#ifdef BOARD_V4
    // V4: bit-bang SPI (MOSI/SCK swapped on PCB)
    BitBangSPIDevice lora_spi(PIN_MOSI, PIN_MISO, PIN_SCK, PIN_CS);
#elif defined(BOARD_V5)
    // V5: hardware SPI1 (MOSI/SCK routing fixed in PCB)
    SPIDevice lora_spi(Board::LORA_SPI_PORT, PIN_CS);
#else
    // V3: hardware SPI
    SPIDevice lora_spi(SPI_PORT, PIN_CS);
#endif
    SX1262 lora(lora_spi, PIN_RST, PIN_DIO1, PIN_BUSY);
#else
    SX1276 lora(SPI_PORT, PIN_CS, PIN_RST, PIN_DIO0);
#endif

    if (!initializeHardware(lora, led)) {
        led.setPixel(0, 255, 0, 0);  // Red for error
        led.show();
        // panic("Hardware initialization failed!");
    }

    // Initialize network statistics
    NetworkStats network_stats;

    if (is_hub) {
        // Hub mode initialization
        log.info("=== STARTING AS HUB ===");

        Flash flash;
        HubConfigManager hub_config_manager(flash);

        // Hub uses address 0x0000
        ReliableMessenger messenger(&lora, ADDRESS_HUB, &network_stats);
        AddressManager address_manager;
        if (address_manager.load(flash)) {
            log.info("Loaded %zu registered nodes from flash",
                     address_manager.getRegisteredNodeCount());
        } else {
            log.info("No saved registry found - starting fresh");
        }
        HubRouter hub_router(address_manager, messenger);

// Create appropriate hub mode
#ifdef HARDWARE_CONTROLLER
        log.info("Starting CONTROLLER mode");
        ControllerMode mode(messenger, lora, led, &address_manager, &hub_router, &network_stats);
        mode.run();
#else
        // Non-controller hardware running as hub (emergency mode)
        log.warn("Non-controller hardware running as HUB!");
        HubMode mode(messenger, lora, led, &address_manager, &hub_router, &network_stats);
        mode.run();
#endif

    } else {
        // Node mode initialization
        log.info("=== STARTING AS NODE ===");

        NodeConfiguration node_config;
        Flash flash;
        NodeConfigManager config_manager(flash);

#ifdef HARDWARE_SENSOR
        // Sensor nodes get address from PMU RAM, not flash
        // SensorMode handles registration on cold start via attemptDeferredRegistration()
        uint16_t current_address = ADDRESS_UNREGISTERED;
        log.info("Sensor node - address managed by PMU state");

        // Create messenger with unregistered address - will be set by SensorMode
        ReliableMessenger messenger(&lora, current_address, &network_stats);

        // Get device ID for re-registration callback
        uint64_t device_id = getDeviceId();
        VariantInfo variant = getVariantInfo();

        // Set up registration success callback (update messenger address only, not flash)
        messenger.setRegistrationSuccessCallback([](uint16_t new_address) {
            printf("Registered with address 0x%04X (stored in PMU RAM)\n", new_address);
        });

        auto reregistration_callback = makeReregistrationCallback(messenger, device_id, variant);

        // No registration attempt here - SensorMode handles it on cold start
        log.info("Starting SENSOR mode");
        SensorMode mode(messenger, lora, led, nullptr, nullptr, &network_stats);
        mode.setReregistrationCallback(reregistration_callback);
        mode.run();
#else
        // Non-sensor nodes: use flash-based address management
        // Start with unregistered address
        uint16_t current_address = ADDRESS_UNREGISTERED;

        // Check for saved configuration
        if (config_manager.loadConfiguration(node_config) &&
            node_config.assigned_address != ADDRESS_UNREGISTERED) {
            // Force re-registration if firmware version changed
            if (node_config.firmware_version != BRAMBLE_FIRMWARE_VERSION) {
                log.info("Firmware changed (0x%08lX -> 0x%08lX) - forcing re-registration",
                         node_config.firmware_version, BRAMBLE_FIRMWARE_VERSION);
                // Keep ADDRESS_UNREGISTERED to trigger registration
            } else {
                current_address = node_config.assigned_address;
            }
        }

        // Create messenger with current address
        ReliableMessenger messenger(&lora, current_address, &network_stats);

        // Get device ID for registration
        uint64_t device_id = getDeviceId();

        // Get variant info for registration
        VariantInfo variant = getVariantInfo();

        // Set up registration success callback (save new address to flash)
        messenger.setRegistrationSuccessCallback(
            [&config_manager, device_id](uint16_t new_address) {
                printf("Saving new address 0x%04X to flash\n", new_address);
                NodeConfiguration config;
                config.assigned_address = new_address;
                config.device_id = device_id;
                if (config_manager.saveConfiguration(config)) {
                    printf("Configuration saved successfully\n");
                } else {
                    printf("ERROR: Failed to save configuration\n");
                }
            });

        // Only register if we don't have a saved address.
        // If we have one, the hub will request re-registration via PENDING_FLAG_REREGISTER
        // in the heartbeat response if there's an address conflict.
        if (current_address == ADDRESS_UNREGISTERED) {
            log.info("No saved address - registering with hub...");
            if (attemptRegistration(messenger, lora, config_manager, device_id)) {
                current_address = messenger.getNodeAddress();
                log.info("Registration successful - using address 0x%04X", current_address);
            } else {
                log.error("Registration failed and no saved address!");
            }
        } else {
            log.info("Using saved address 0x%04X", current_address);
        }

        auto reregistration_callback = makeReregistrationCallback(messenger, device_id, variant);

// Create appropriate node mode
#ifdef HARDWARE_IRRIGATION
        log.info("Starting IRRIGATION mode");
        IrrigationMode mode(messenger, lora, led, nullptr, nullptr, &network_stats);
        mode.setAddressSavedCallback([&config_manager, device_id](uint16_t new_address) {
            printf("Saving new address 0x%04X to flash\n", new_address);
            NodeConfiguration config;
            config.assigned_address = new_address;
            config.device_id = device_id;
            if (config_manager.saveConfiguration(config)) {
                printf("Configuration saved successfully\n");
            } else {
                printf("ERROR: Failed to save configuration\n");
            }
        });
        mode.run();
#elif HARDWARE_GREENHOUSE
        log.info("Starting GREENHOUSE mode");
        GreenhouseMode mode(messenger, lora, led, nullptr, nullptr, &network_stats);
        mode.setReregistrationCallback(reregistration_callback);
        mode.run();
#elif HARDWARE_DUCK_DOOR
        log.info("Starting DUCK_DOOR mode");
        DuckDoorMode mode(messenger, lora, led, nullptr, nullptr, &network_stats);
        mode.setReregistrationCallback(reregistration_callback);
        mode.run();
#elif HARDWARE_CONTROLLER
        // Controller hardware running as node (unusual but possible)
        log.warn("Controller hardware running as NODE!");
        log.info("Starting CONTROLLER NODE mode (using hub mode)");
        HubMode mode(messenger, lora, led, nullptr, nullptr, &network_stats);
        mode.setReregistrationCallback(reregistration_callback);
        mode.run();
#else
        // Generic node
        log.info("Starting GENERIC mode");
        ApplicationMode mode(messenger, lora, led, nullptr, nullptr, &network_stats);
        mode.setReregistrationCallback(reregistration_callback);
        mode.run();
#endif
#endif  // HARDWARE_SENSOR
    }

    return 0;  // Should never reach here
}

bool initializeHardware(RadioInterface &lora, NeoPixel &led)
{
    Logger log("Hardware");

#if defined(BOARD_V4) || defined(BOARD_V5)
    // V4/V5: external flash on dedicated SPI0 (LoRa is on SPI1 / bit-bang)

    // Deselect external flash CS and deassert RST BEFORE SPI init.
    // CS can float low on power-up, causing the flash to respond to
    // SPI initialization traffic and enter an unknown state.
    // Set output value before enabling driver to avoid a LOW glitch —
    // gpio_init() clears the output register to 0.
    gpio_init(Board::FLASH_PIN_CS);
    gpio_put(Board::FLASH_PIN_CS, 1);
    gpio_set_dir(Board::FLASH_PIN_CS, GPIO_OUT);
    gpio_init(Board::FLASH_PIN_RST);
    gpio_put(Board::FLASH_PIN_RST, 1);
    gpio_set_dir(Board::FLASH_PIN_RST, GPIO_OUT);

    spi_init(Board::FLASH_SPI_PORT, 1000 * 1000);
    gpio_set_function(Board::FLASH_PIN_MISO, GPIO_FUNC_SPI);
    gpio_set_function(Board::FLASH_PIN_SCK, GPIO_FUNC_SPI);
    gpio_set_function(Board::FLASH_PIN_MOSI, GPIO_FUNC_SPI);

#ifdef BOARD_V5
    // V5: LoRa on hardware SPI1 — pin mux MISO/SCK/MOSI here.
    // CS is software-controlled (kept as SIO), driven high before any SPI traffic.
    gpio_init(Board::LORA_PIN_CS);
    gpio_put(Board::LORA_PIN_CS, 1);
    gpio_set_dir(Board::LORA_PIN_CS, GPIO_OUT);

    spi_init(Board::LORA_SPI_PORT, 1000 * 1000);
    gpio_set_function(Board::LORA_PIN_MISO, GPIO_FUNC_SPI);
    gpio_set_function(Board::LORA_PIN_SCK, GPIO_FUNC_SPI);
    gpio_set_function(Board::LORA_PIN_MOSI, GPIO_FUNC_SPI);
#endif
#else
    // V3: SPI1 shared by LoRa + flash
    spi_init(SPI_PORT, 1000 * 1000);
    gpio_set_function(PIN_MISO, GPIO_FUNC_SPI);
    gpio_set_function(PIN_CS, GPIO_FUNC_SIO);
    gpio_set_function(PIN_SCK, GPIO_FUNC_SPI);
    gpio_set_function(PIN_MOSI, GPIO_FUNC_SPI);

    // Chip select is active-low, so we'll initialise it to a driven-high state
    gpio_set_dir(PIN_CS, GPIO_OUT);
    gpio_put(PIN_CS, 1);

    // Deselect external flash CS (GPIO 6) BEFORE any SPI operations.
    // Flash shares SPI1 with LoRa — if its CS floats LOW during LoRa init,
    // the flash drives MISO and corrupts SX1262 register reads.
    constexpr uint PIN_FLASH_CS = 6;
    gpio_init(PIN_FLASH_CS);
    gpio_put(PIN_FLASH_CS, 1);  // Deselect flash (before enabling driver)
    gpio_set_dir(PIN_FLASH_CS, GPIO_OUT);
#endif

    log.debug("System Clock: %d Hz, USB Clock: %d Hz", clock_get_hz(clk_sys),
              clock_get_hz(clk_usb));

    // Initialize LoRa module
    if (!lora.begin()) {
        log.error("Failed to initialize LoRa module!");
        return false;
    }

    // Configure LoRa parameters
    lora.setFrequency(915000000);  // 915 MHz for US
    lora.setTxPower(20);  // Max power for range (hub now on carrier board, no Feather UART EMI)
    lora.setBandwidth(125000);  // 125 kHz
    lora.setSpreadingFactor(9);
    lora.setCodingRate(5);
    lora.setPreambleLength(8);
    lora.setCrc(true);  // Enable CRC

    log.info("LoRa module initialized successfully");

    // Enable interrupt mode for efficient operation
    if (lora.enableInterruptMode()) {
        log.debug("Interrupt mode enabled - efficient power usage");
    } else {
        log.warn("Failed to enable interrupt mode - using polling");
    }

    // Start in receive mode
    lora.startReceive();

    return true;
}

uint64_t getDeviceId()
{
    pico_unique_board_id_t board_id;
    pico_get_unique_board_id(&board_id);

    // Convert 8-byte array to 64-bit value
    uint64_t id = 0;
    for (int i = 0; i < 8; i++) {
        id = (id << 8) | board_id.id[i];
    }

    return id;
}

bool attemptRegistration(ReliableMessenger &messenger, RadioInterface &lora,
                         NodeConfigManager &config_manager, uint64_t device_id)
{
    Logger log("Registration");

    log.info("Attempting registration with hub...");
    char id_hex[17];
    bramble::format::uint64_to_hex(device_id, id_hex, sizeof(id_hex));
    log.info("Device ID: 0x%s", id_hex);

    // Get variant info
    VariantInfo variant = getVariantInfo();

    // Send registration request and store sequence number
    uint8_t registration_seq = messenger.sendRegistrationRequest(
        ADDRESS_HUB, device_id, variant.node_type, variant.capabilities, BRAMBLE_FIRMWARE_VERSION,
        variant.variant_name);
    if (registration_seq == 0) {
        log.error("Failed to send registration request");
        return false;
    }

    // Wait for response
    uint32_t start_time = to_ms_since_boot(get_absolute_time());
    uint32_t timeout_ms = 5000;  // 5 second timeout

    while (to_ms_since_boot(get_absolute_time()) - start_time < timeout_ms) {
        // CRITICAL: Process message queue to actually send the registration request
        // Without this, the message stays queued and never transmits!
        messenger.update();

        // Check for interrupt
        if (lora.isInterruptPending()) {
            lora.handleInterrupt();
        }

        // Check for message
        if (lora.isMessageReady()) {
            uint8_t buffer[256];
            int len = lora.receive(buffer, sizeof(buffer));

            if (len > 0) {
                // Let messenger process it (will handle registration response)
                if (messenger.processIncomingMessage(buffer, len)) {
                    // Check if we got a new address
                    uint16_t new_addr = messenger.getNodeAddress();
                    if (new_addr != ADDRESS_UNREGISTERED) {
                        log.info("Got address assignment: 0x%04X", new_addr);

                        // CRITICAL: Cancel the pending registration message to prevent retries
                        // The registration succeeded, so we don't want it retrying in application
                        // mode
                        messenger.cancelPendingMessage(registration_seq);

                        // Save to flash with runtime-assigned fields only
                        // (node_type, capabilities, variant_name come from getVariantInfo())
                        NodeConfiguration save_config = {};
                        save_config.assigned_address = new_addr;
                        save_config.device_id = device_id;
                        save_config.firmware_version = BRAMBLE_FIRMWARE_VERSION;

                        if (config_manager.saveConfiguration(save_config)) {
                            log.debug("Configuration saved to flash");
                        }

                        return true;
                    }
                }
            }
        }

        sleep_ms(10);
    }

    log.warn("Registration timeout");
    return false;
}

void processIncomingMessage(uint8_t *rx_buffer, int rx_len, ReliableMessenger &messenger,
                            AddressManager *address_manager, HubRouter *hub_router,
                            uint32_t current_time, NetworkStats *network_stats,
                            RadioInterface *lora)
{
    Logger log("Message");

    // Process message with reliable messenger (handles ACKs, sensor data, etc.)
    messenger.processIncomingMessage(rx_buffer, rx_len);

    // Record statistics if available
    if (network_stats && lora && rx_len >= static_cast<int>(sizeof(MessageHeader))) {
        const MessageHeader *header = reinterpret_cast<const MessageHeader *>(rx_buffer);
        network_stats->recordMessageReceived(header->src_addr, lora->getRssi(), lora->getSnr(),
                                             false);
    }

    // If not a hub, we're done
    if (!hub_router || !address_manager || rx_len < static_cast<int>(sizeof(MessageHeader))) {
        return;
    }

    // Hub-specific processing
    const MessageHeader *header = reinterpret_cast<const MessageHeader *>(rx_buffer);
    uint16_t source_address = header->src_addr;

    // Update node activity tracking
    address_manager->updateLastSeen(source_address, current_time);
    hub_router->updateRouteOnline(source_address);

    // Handle registration requests
    if (header->type == MSG_TYPE_REGISTRATION) {
        const Message *msg = reinterpret_cast<const Message *>(rx_buffer);
        const RegistrationPayload *reg_payload =
            reinterpret_cast<const RegistrationPayload *>(msg->payload);

        // valve_count is the trailing payload field; older firmware sends a shorter
        // payload without it. Only read it when the full struct was received, else
        // default to 0 (unknown) for backward compatibility.
        uint8_t valve_count = 0;
        if (rx_len >= static_cast<int>(sizeof(MessageHeader) + sizeof(RegistrationPayload))) {
            valve_count = reg_payload->valve_count;
        }

        // Register the node with AddressManager
        uint16_t assigned_addr = address_manager->registerNode(
            reg_payload->device_id, reg_payload->node_type, reg_payload->capabilities,
            reg_payload->firmware_ver, reg_payload->device_name, valve_count);

        // Determine registration status
        uint8_t status = REG_SUCCESS;
        if (assigned_addr == 0x0000) {
            // Registration failed
            if (address_manager->isDeviceRegistered(reg_payload->device_id)) {
                status = REG_ERROR_DUPLICATE;
            } else {
                status = REG_ERROR_FULL;
            }
        }

        // Send registration response
        messenger.sendRegistrationResponse(header->src_addr,  // Send back to requesting node
                                           reg_payload->device_id, assigned_addr, status,
                                           30,                  // Retry interval in seconds
                                           current_time / 1000  // Network time in seconds
        );

        if (status == REG_SUCCESS) {
            char reg_hex[17];
            bramble::format::uint64_to_hex(reg_payload->device_id, reg_hex, sizeof(reg_hex));
            log.info("Successfully registered node 0x%s with address 0x%04X", reg_hex,
                     assigned_addr);

            // Clear stale update queue — node will reset its sequence on re-register
            hub_router->clearPendingUpdates(assigned_addr);
        }
    }

    // Handle heartbeat messages with status logging
    if (header->type == MSG_TYPE_HEARTBEAT) {
        const HeartbeatPayload *heartbeat =
            reinterpret_cast<const HeartbeatPayload *>(rx_buffer + sizeof(MessageHeader));

        log.info("Heartbeat from 0x%04X: uptime=%lus, battery=%u%%, signal=%u, sensors=0x%02X",
                 source_address, heartbeat->uptime_seconds, heartbeat->battery_level,
                 heartbeat->signal_strength, heartbeat->active_sensors);
    }

    // Handle CHECK_UPDATES from nodes
    if (header->type == MSG_TYPE_CHECK_UPDATES) {
        const Message *msg = reinterpret_cast<const Message *>(rx_buffer);
        const CheckUpdatesPayload *payload =
            reinterpret_cast<const CheckUpdatesPayload *>(msg->payload);

        log.info("CHECK_UPDATES from 0x%04X (node_seq=%d)", source_address, payload->node_sequence);

        hub_router->handleCheckUpdates(source_address, payload->node_sequence);
    }

    // Try to route the message if it's not for the hub
    hub_router->processMessage(rx_buffer, rx_len, source_address);
}
