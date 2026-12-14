"""Duck door node protocol helpers.

Mirrors src/lora/message.h (ACTUATOR_DOOR, CMD_CONFIGURE, DoorSetting,
DoorEventData) and src/util/door_controller.h (State, FaultReason).
"""
import struct
from typing import Optional

from event_types import EventCode

ACTUATOR_DOOR = 5

# Actuator commands (ActuatorCommand in message.h)
DOOR_ACTIONS = {
    'open': 1,    # CMD_TURN_ON
    'close': 0,   # CMD_TURN_OFF
    'stop': 4,    # CMD_STOP
}
CMD_CONFIGURE = 6

# DoorSetting ids and how to turn an API value into the 16-bit wire value.
# Enum settings take strings; numeric settings take integers in their unit.
LIMIT_POLARITIES = ['normally_open', 'normally_closed']
OPEN_DIRECTIONS = ['forward', 'reverse']

DOOR_SETTINGS = {
    'limit_polarity': (0x01, LIMIT_POLARITIES),
    'open_direction': (0x02, OPEN_DIRECTIONS),
    'travel_timeout_s': (0x03, (1, 600)),
    'stall_current_ma': (0x04, (100, 3000)),
    'stall_time_ms': (0x05, (10, 5000)),
    'inrush_blanking_ms': (0x06, (0, 5000)),
}

# DoorController::State / FaultReason, in enum order
DOOR_STATES = ['unknown', 'open', 'closed', 'opening', 'closing', 'stopped', 'fault']
DOOR_FAULTS = ['none', 'stall', 'timeout', 'both_limits', 'wrong_limit']

DOOR_EVENT_CODES = {
    int(EventCode.EVENT_DOOR_OPENING),
    int(EventCode.EVENT_DOOR_CLOSING),
    int(EventCode.EVENT_DOOR_OPENED),
    int(EventCode.EVENT_DOOR_CLOSED),
    int(EventCode.EVENT_DOOR_STOPPED),
    int(EventCode.EVENT_DOOR_FAULT),
    int(EventCode.EVENT_DOOR_STATUS),
    int(EventCode.EVENT_DOOR_TELEMETRY),
}

# Events whose peak_current_ma and travel_ms describe a move that just finished.
# Every door event carries a freshly sampled supply voltage, but only these
# carry a meaningful motor current — the driver's current mirror reads zero
# while coasting, so a periodic sample at rest is always 0.
DOOR_MOVE_EVENT_CODES = {
    int(EventCode.EVENT_DOOR_OPENED),
    int(EventCode.EVENT_DOOR_CLOSED),
    int(EventCode.EVENT_DOOR_STOPPED),
    int(EventCode.EVENT_DOOR_FAULT),
}

# Which door command each event confirms. OPENED/CLOSED also confirm because
# a command at the target limit reports the limit state rather than a move.
DOOR_ACTION_FOR_EVENT = {
    int(EventCode.EVENT_DOOR_OPENING): 'open',
    int(EventCode.EVENT_DOOR_OPENED): 'open',
    int(EventCode.EVENT_DOOR_CLOSING): 'close',
    int(EventCode.EVENT_DOOR_CLOSED): 'close',
    int(EventCode.EVENT_DOOR_STOPPED): 'stop',
}

# DoorEventData: state, fault_reason, travel_ms, peak_current_milliamps,
# supply_millivolts, limit_polarity, open_direction (packed, little-endian)
_DOOR_EVENT_FORMAT = '<BBIHHBB'
_DOOR_EVENT_SIZE = struct.calcsize(_DOOR_EVENT_FORMAT)


def _name(names: list[str], index: int) -> str:
    return names[index] if 0 <= index < len(names) else f'unknown_{index}'


def decode_door_event(data_hex: str) -> Optional[dict]:
    """Decode DoorEventData from an event's hex payload, or None if too short."""
    try:
        data = bytes.fromhex(data_hex or '')
    except ValueError:
        return None
    if len(data) < _DOOR_EVENT_SIZE:
        return None
    (state, fault, travel_ms, peak_ma, supply_mv,
     polarity, direction) = struct.unpack_from(_DOOR_EVENT_FORMAT, data)
    return {
        'state': _name(DOOR_STATES, state),
        'fault_reason': _name(DOOR_FAULTS, fault),
        'travel_ms': travel_ms,
        'peak_current_ma': peak_ma,
        'supply_mv': supply_mv,
        'limit_polarity': _name(LIMIT_POLARITIES, polarity),
        'open_direction': _name(OPEN_DIRECTIONS, direction),
    }


def encode_door_settings(settings: dict) -> list[tuple[int, int]]:
    """Validate API settings and return (setting_id, wire_value) pairs.

    Raises:
        ValueError: on an unknown setting or out-of-range value
    """
    pairs = []
    for key, value in settings.items():
        if key not in DOOR_SETTINGS:
            raise ValueError(f'Unknown setting: {key}')
        setting_id, allowed = DOOR_SETTINGS[key]
        if isinstance(allowed, list):
            if value not in allowed:
                raise ValueError(f'{key} must be one of {allowed}')
            pairs.append((setting_id, allowed.index(value)))
        else:
            low, high = allowed
            if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                raise ValueError(f'{key} must be an integer {low}-{high}')
            pairs.append((setting_id, value))
    return pairs
