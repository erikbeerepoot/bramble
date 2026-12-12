#pragma once

#include <cstdint>

/**
 * @brief Closed-loop door state machine (limit switches + stall + timeout)
 *
 * Hardware-free: the caller passes in limit and current readings each update()
 * and applies motorCommand() to the motor driver. Directions are "open" and
 * "close"; mapping them to the motor's forward/reverse is the caller's job.
 *
 * A move stops when:
 *  - the target limit becomes active (normal end of travel)
 *  - current stays above the stall threshold for stall_time_ms, after the
 *    inrush blanking window (Fault: Stall)
 *  - travel exceeds travel_timeout_ms (Fault: Timeout)
 *  - the opposite limit becomes active mid-travel (Fault: WrongLimit)
 *  - both limits read active (Fault: BothLimits)
 * Every stop brakes for brake_ms, then coasts.
 *
 * A new open/close command clears a fault. A closing stall is not retried.
 */
class DoorController {
public:
    enum class State : uint8_t {
        Unknown,  // between limits, position not known
        Open,
        Closed,
        Opening,
        Closing,
        Stopped,  // stopped mid-travel by request
        Fault
    };

    enum class FaultReason : uint8_t {
        None,
        Stall,
        Timeout,
        BothLimits,
        WrongLimit
    };

    enum class MotorCommand : uint8_t {
        Coast,
        Open,
        Close,
        Brake
    };

    struct Config {
        uint32_t travel_timeout_ms = 30000;
        uint32_t stall_current_milliamps = 1300;  // below the board's ~1.5A hardware trip
        uint32_t stall_time_ms = 300;
        uint32_t inrush_blanking_ms = 500;
        uint32_t brake_ms = 100;
    };

    struct Inputs {
        bool open_limit_active = false;
        bool closed_limit_active = false;
        uint32_t current_milliamps = 0;
    };

    /** @brief Result of the most recent move */
    struct MoveSummary {
        uint32_t travel_ms = 0;
        uint32_t peak_current_milliamps = 0;
    };

    void setConfig(const Config &config) { config_ = config; }
    const Config &config() const { return config_; }

    /** @brief Set the initial state from the limit switches */
    void begin(const Inputs &inputs);

    /** @return false if already at the open limit */
    bool requestOpen(uint32_t now_ms, const Inputs &inputs);
    /** @return false if already at the closed limit */
    bool requestClose(uint32_t now_ms, const Inputs &inputs);
    void requestStop(uint32_t now_ms);

    /**
     * @brief Advance the state machine; call often while moving (every few ms)
     * @return true if state() changed on this call
     */
    bool update(uint32_t now_ms, const Inputs &inputs);

    State state() const { return state_; }
    FaultReason faultReason() const { return fault_reason_; }
    MotorCommand motorCommand() const { return motor_command_; }
    bool isMoving() const { return state_ == State::Opening || state_ == State::Closing; }
    /** @brief True while moving or braking; the caller should keep updating */
    bool isBusy() const { return motor_command_ != MotorCommand::Coast; }
    const MoveSummary &lastMove() const { return last_move_; }

    static const char *stateName(State state);
    static const char *faultReasonName(FaultReason reason);

private:
    bool startMove(State moving_state, uint32_t now_ms, const Inputs &inputs);
    void finishMove(State final_state, FaultReason reason, uint32_t now_ms);
    static State stateFromLimits(const Inputs &inputs);

    Config config_;
    State state_ = State::Unknown;
    FaultReason fault_reason_ = FaultReason::None;
    MotorCommand motor_command_ = MotorCommand::Coast;

    uint32_t move_started_ms_ = 0;
    uint32_t brake_started_ms_ = 0;
    uint32_t over_current_since_ms_ = 0;
    bool over_current_ = false;
    bool opposite_limit_was_active_ = false;
    MoveSummary last_move_;
};
