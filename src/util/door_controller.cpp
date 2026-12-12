#include "door_controller.h"

void DoorController::begin(const Inputs &inputs)
{
    motor_command_ = MotorCommand::Coast;
    fault_reason_ = FaultReason::None;
    state_ = stateFromLimits(inputs);
    if (inputs.open_limit_active && inputs.closed_limit_active) {
        state_ = State::Fault;
        fault_reason_ = FaultReason::BothLimits;
    }
}

bool DoorController::requestOpen(uint32_t now_ms, const Inputs &inputs)
{
    if (inputs.open_limit_active && !inputs.closed_limit_active) {
        motor_command_ = MotorCommand::Coast;
        state_ = State::Open;
        fault_reason_ = FaultReason::None;
        return false;
    }
    return startMove(State::Opening, now_ms, inputs);
}

bool DoorController::requestClose(uint32_t now_ms, const Inputs &inputs)
{
    if (inputs.closed_limit_active && !inputs.open_limit_active) {
        motor_command_ = MotorCommand::Coast;
        state_ = State::Closed;
        fault_reason_ = FaultReason::None;
        return false;
    }
    return startMove(State::Closing, now_ms, inputs);
}

void DoorController::requestStop(uint32_t now_ms)
{
    if (isMoving()) {
        finishMove(State::Stopped, FaultReason::None, now_ms);
    }
}

bool DoorController::startMove(State moving_state, uint32_t now_ms, const Inputs &inputs)
{
    if (inputs.open_limit_active && inputs.closed_limit_active) {
        motor_command_ = MotorCommand::Coast;
        state_ = State::Fault;
        fault_reason_ = FaultReason::BothLimits;
        return false;
    }

    state_ = moving_state;
    fault_reason_ = FaultReason::None;
    motor_command_ = moving_state == State::Opening ? MotorCommand::Open : MotorCommand::Close;
    move_started_ms_ = now_ms;
    over_current_ = false;
    opposite_limit_was_active_ =
        moving_state == State::Opening ? inputs.closed_limit_active : inputs.open_limit_active;
    last_move_ = MoveSummary{};
    return true;
}

void DoorController::finishMove(State final_state, FaultReason reason, uint32_t now_ms)
{
    last_move_.travel_ms = now_ms - move_started_ms_;
    state_ = final_state;
    fault_reason_ = reason;
    motor_command_ = MotorCommand::Brake;
    brake_started_ms_ = now_ms;
}

bool DoorController::update(uint32_t now_ms, const Inputs &inputs)
{
    State previous_state = state_;

    if (motor_command_ == MotorCommand::Brake) {
        if (now_ms - brake_started_ms_ >= config_.brake_ms) {
            motor_command_ = MotorCommand::Coast;
        }
        return state_ != previous_state;
    }

    if (!isMoving()) {
        // Idle: follow the limits so a door moved by hand is reported. A fault
        // is only cleared by a new command; Stopped is kept until a limit is hit.
        if (state_ == State::Fault) {
            return false;
        }
        if (inputs.open_limit_active && inputs.closed_limit_active) {
            state_ = State::Fault;
            fault_reason_ = FaultReason::BothLimits;
        } else {
            State from_limits = stateFromLimits(inputs);
            if (!(state_ == State::Stopped && from_limits == State::Unknown)) {
                state_ = from_limits;
            }
        }
        return state_ != previous_state;
    }

    // Moving
    uint32_t elapsed_ms = now_ms - move_started_ms_;
    if (inputs.current_milliamps > last_move_.peak_current_milliamps) {
        last_move_.peak_current_milliamps = inputs.current_milliamps;
    }

    bool opening = state_ == State::Opening;
    bool target_limit = opening ? inputs.open_limit_active : inputs.closed_limit_active;
    bool opposite_limit = opening ? inputs.closed_limit_active : inputs.open_limit_active;

    if (target_limit && opposite_limit) {
        finishMove(State::Fault, FaultReason::BothLimits, now_ms);
    } else if (target_limit) {
        finishMove(opening ? State::Open : State::Closed, FaultReason::None, now_ms);
    } else if (opposite_limit && !opposite_limit_was_active_) {
        finishMove(State::Fault, FaultReason::WrongLimit, now_ms);
    } else if (elapsed_ms >= config_.travel_timeout_ms) {
        finishMove(State::Fault, FaultReason::Timeout, now_ms);
    } else if (elapsed_ms >= config_.inrush_blanking_ms &&
               inputs.current_milliamps > config_.stall_current_milliamps) {
        if (!over_current_) {
            over_current_ = true;
            over_current_since_ms_ = now_ms;
        } else if (now_ms - over_current_since_ms_ >= config_.stall_time_ms) {
            finishMove(State::Fault, FaultReason::Stall, now_ms);
        }
    } else {
        over_current_ = false;
    }

    // Leaving the opposite limit arms the wrong-limit check
    if (!opposite_limit) {
        opposite_limit_was_active_ = false;
    }

    return state_ != previous_state;
}

DoorController::State DoorController::stateFromLimits(const Inputs &inputs)
{
    if (inputs.open_limit_active && !inputs.closed_limit_active) {
        return State::Open;
    }
    if (inputs.closed_limit_active && !inputs.open_limit_active) {
        return State::Closed;
    }
    return State::Unknown;
}

const char *DoorController::stateName(State state)
{
    switch (state) {
        case State::Unknown:
            return "UNKNOWN";
        case State::Open:
            return "OPEN";
        case State::Closed:
            return "CLOSED";
        case State::Opening:
            return "OPENING";
        case State::Closing:
            return "CLOSING";
        case State::Stopped:
            return "STOPPED";
        case State::Fault:
            return "FAULT";
    }
    return "?";
}

const char *DoorController::faultReasonName(FaultReason reason)
{
    switch (reason) {
        case FaultReason::None:
            return "NONE";
        case FaultReason::Stall:
            return "STALL";
        case FaultReason::Timeout:
            return "TIMEOUT";
        case FaultReason::BothLimits:
            return "BOTH_LIMITS";
        case FaultReason::WrongLimit:
            return "WRONG_LIMIT";
    }
    return "?";
}
