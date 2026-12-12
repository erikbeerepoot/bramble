#include "door_controller_tests.h"

#include "util/door_controller.h"

namespace {
using State = DoorController::State;
using FaultReason = DoorController::FaultReason;
using MotorCommand = DoorController::MotorCommand;
using Inputs = DoorController::Inputs;

Inputs limits(bool open_active, bool closed_active, uint32_t current_milliamps = 0)
{
    Inputs inputs;
    inputs.open_limit_active = open_active;
    inputs.closed_limit_active = closed_active;
    inputs.current_milliamps = current_milliamps;
    return inputs;
}

// Run update() every 10ms from start_ms up to (not including) end_ms
void runUntil(DoorController &door, uint32_t start_ms, uint32_t end_ms, const Inputs &inputs)
{
    for (uint32_t now_ms = start_ms; now_ms < end_ms; now_ms += 10) {
        door.update(now_ms, inputs);
    }
}

bool testBootStates()
{
    DoorController door;
    door.begin(limits(true, false));
    TEST_ASSERT(door.state() == State::Open);
    door.begin(limits(false, true));
    TEST_ASSERT(door.state() == State::Closed);
    door.begin(limits(false, false));
    TEST_ASSERT(door.state() == State::Unknown);
    door.begin(limits(true, true));
    TEST_ASSERT(door.state() == State::Fault);
    TEST_ASSERT(door.faultReason() == FaultReason::BothLimits);
    TEST_ASSERT(door.motorCommand() == MotorCommand::Coast);
    return true;
}

bool testOpenReachesLimitThenBrakesAndCoasts()
{
    DoorController door;
    door.begin(limits(false, true));
    TEST_ASSERT(door.requestOpen(0, limits(false, true)));
    TEST_ASSERT(door.state() == State::Opening);
    TEST_ASSERT(door.motorCommand() == MotorCommand::Open);

    // Leaves the closed limit, travels, then reaches the open limit
    runUntil(door, 10, 2000, limits(false, false, 800));
    TEST_ASSERT(door.state() == State::Opening);
    TEST_ASSERT(door.update(2000, limits(true, false, 800)));
    TEST_ASSERT(door.state() == State::Open);
    TEST_ASSERT(door.motorCommand() == MotorCommand::Brake);
    TEST_ASSERT_EQUAL(2000, door.lastMove().travel_ms);
    TEST_ASSERT_EQUAL(800, door.lastMove().peak_current_milliamps);

    door.update(2050, limits(true, false));
    TEST_ASSERT(door.motorCommand() == MotorCommand::Brake);
    door.update(2100, limits(true, false));
    TEST_ASSERT(door.motorCommand() == MotorCommand::Coast);
    TEST_ASSERT(door.state() == State::Open);
    return true;
}

bool testRequestAtTargetLimitIsNoOp()
{
    DoorController door;
    door.begin(limits(true, false));
    TEST_ASSERT(!door.requestOpen(0, limits(true, false)));
    TEST_ASSERT(door.state() == State::Open);
    TEST_ASSERT(door.motorCommand() == MotorCommand::Coast);
    return true;
}

bool testStallAfterBlanking()
{
    DoorController door;
    DoorController::Config config;
    config.inrush_blanking_ms = 500;
    config.stall_current_milliamps = 1300;
    config.stall_time_ms = 300;
    door.setConfig(config);
    door.begin(limits(true, false));
    door.requestClose(0, limits(true, false));

    // Inrush above threshold inside the blanking window is ignored
    runUntil(door, 10, 500, limits(false, false, 2000));
    TEST_ASSERT(door.state() == State::Closing);

    // A short spike after blanking is ignored
    runUntil(door, 500, 700, limits(false, false, 1500));
    runUntil(door, 700, 1000, limits(false, false, 900));
    TEST_ASSERT(door.state() == State::Closing);

    // Sustained over-current stalls
    runUntil(door, 1000, 1290, limits(false, false, 1500));
    TEST_ASSERT(door.state() == State::Closing);
    runUntil(door, 1290, 1320, limits(false, false, 1500));
    TEST_ASSERT(door.state() == State::Fault);
    TEST_ASSERT(door.faultReason() == FaultReason::Stall);
    TEST_ASSERT(door.motorCommand() == MotorCommand::Brake);
    return true;
}

bool testTravelTimeout()
{
    DoorController door;
    DoorController::Config config;
    config.travel_timeout_ms = 5000;
    door.setConfig(config);
    door.begin(limits(false, false));
    door.requestOpen(0, limits(false, false));
    runUntil(door, 10, 5000, limits(false, false, 500));
    TEST_ASSERT(door.state() == State::Opening);
    door.update(5000, limits(false, false, 500));
    TEST_ASSERT(door.state() == State::Fault);
    TEST_ASSERT(door.faultReason() == FaultReason::Timeout);
    return true;
}

bool testWrongLimitMidTravel()
{
    DoorController door;
    door.begin(limits(false, true));
    door.requestOpen(0, limits(false, true));
    // Still on the closed limit at start: not a fault
    runUntil(door, 10, 200, limits(false, true, 500));
    TEST_ASSERT(door.state() == State::Opening);
    // Leaves it, then it asserts again: wrong direction / wiring
    runUntil(door, 200, 1000, limits(false, false, 500));
    door.update(1000, limits(false, true, 500));
    TEST_ASSERT(door.state() == State::Fault);
    TEST_ASSERT(door.faultReason() == FaultReason::WrongLimit);
    return true;
}

bool testBothLimitsWhileMoving()
{
    DoorController door;
    door.begin(limits(false, false));
    door.requestClose(0, limits(false, false));
    door.update(100, limits(true, true, 500));
    TEST_ASSERT(door.state() == State::Fault);
    TEST_ASSERT(door.faultReason() == FaultReason::BothLimits);
    return true;
}

bool testStopThenCommandClearsFault()
{
    DoorController door;
    door.begin(limits(false, false));
    door.requestOpen(0, limits(false, false));
    door.requestStop(300);
    TEST_ASSERT(door.state() == State::Stopped);
    TEST_ASSERT(door.motorCommand() == MotorCommand::Brake);
    door.update(400, limits(false, false));
    TEST_ASSERT(door.motorCommand() == MotorCommand::Coast);
    TEST_ASSERT(door.state() == State::Stopped);

    // Fault, then a new command clears it
    DoorController::Config config;
    config.travel_timeout_ms = 100;
    door.setConfig(config);
    door.requestClose(1000, limits(false, false));
    door.update(1100, limits(false, false));
    TEST_ASSERT(door.state() == State::Fault);
    door.update(1300, limits(false, false));
    TEST_ASSERT(door.state() == State::Fault);  // faults latch while idle
    TEST_ASSERT(door.requestOpen(2000, limits(false, false)));
    TEST_ASSERT(door.state() == State::Opening);
    TEST_ASSERT(door.faultReason() == FaultReason::None);
    return true;
}

bool testIdleFollowsLimits()
{
    DoorController door;
    door.begin(limits(false, false));
    TEST_ASSERT(door.update(0, limits(false, true)));
    TEST_ASSERT(door.state() == State::Closed);
    TEST_ASSERT(door.update(10, limits(false, false)));
    TEST_ASSERT(door.state() == State::Unknown);
    return true;
}
}  // namespace

const TestCase door_controller_test_suite[] = {
    {"Boot states from limits", testBootStates},
    {"Open reaches limit, brakes, coasts", testOpenReachesLimitThenBrakesAndCoasts},
    {"Request at target limit is a no-op", testRequestAtTargetLimitIsNoOp},
    {"Stall detected after blanking", testStallAfterBlanking},
    {"Travel timeout", testTravelTimeout},
    {"Wrong limit mid-travel", testWrongLimitMidTravel},
    {"Both limits while moving", testBothLimitsWhileMoving},
    {"Stop, fault latch, command clears", testStopThenCommandClearsFault},
    {"Idle follows limits", testIdleFollowsLimits},
};

const size_t door_controller_test_suite_size =
    sizeof(door_controller_test_suite) / sizeof(door_controller_test_suite[0]);
