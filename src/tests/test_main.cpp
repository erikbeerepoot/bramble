#include <stdio.h>

#include "pico/stdlib.h"

#include "config_version_tests.h"
#include "door_controller_tests.h"
#include "reliability_tests.h"
#include "test_framework.h"

/**
 * @brief Test runner for Bramble integration tests
 * Compile with -DRUN_TESTS to build test version
 */

int main()
{
    stdio_init_all();
    sleep_ms(2000);  // Give USB time to enumerate

    printf("\n");
    printf("==========================================\n");
    printf("         BRAMBLE INTEGRATION TESTS        \n");
    printf("==========================================\n");

    TestFramework test_framework;

    // Run reliability test suite
    bool reliability_passed = test_framework.runTestSuite(
        reliability_test_suite, reliability_test_suite_size, "Reliability Tests");

    bool door_controller_passed = test_framework.runTestSuite(
        door_controller_test_suite, door_controller_test_suite_size, "Door Controller Tests");

    bool config_version_passed = test_framework.runTestSuite(
        config_version_test_suite, config_version_test_suite_size, "Config Versioning Tests");

    // Print final results
    test_framework.printResults();

    printf("\n");
    printf("==========================================\n");
    if (reliability_passed && door_controller_passed && config_version_passed) {
        printf("         ALL TESTS PASSED!                \n");
    } else {
        printf("         SOME TESTS FAILED!               \n");
    }
    printf("==========================================\n");

    // Keep the test results visible
    while (true) {
        sleep_ms(1000);
    }

    return (reliability_passed && door_controller_passed && config_version_passed) ? 0 : 1;
}