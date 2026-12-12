# Duck Door Firmware Integration

Software for the duck door daughter board (`plans/duck_door_motor_board.md`).
The DRV8251A H-bridge plugs into J7 on a Bramble v4 node and drives a 12V door
motor. It has two limit switches and analog current sensing.

The greenhouse curtain stack is the model (mode → hub `SEND_ACTUATOR` →
API endpoint → dashboard card). The door uses separate classes rather than
generalizing `CurtainController`. The curtain is open-loop and timed, while
the door is closed-loop (limits + stall), so sharing code would complicate both.

## Pin Map (v4, J7)

| Signal | J7 | Use |
|---|---|---|
| IN1 | PIN_10 | motor drive A (PWM-capable) |
| IN2 | PIN_8 | motor drive B (PWM-capable) |
| LIMIT_OPEN | PIN_7 | input, board pull-up |
| LIMIT_CLOSED | PIN_9 | input, board pull-up |
| I_SENSE | PIN_6 | ADC, 1.575 V/A (1k IPROPI) |
| VM_SENSE | PIN_4 | ADC, 12V divider (ratio from schematic R5/R6) |

Add these as `PIN_DOOR_*` constants in `src/board/bramble_v4_pins.h`, defined
via `J7::PIN_n` like the curtain pins.

## Status (branch `feature/duck-door-node`)

- [x] DoorController + tests (run on host: see `src/tests/door_controller_tests.cpp`)
- [x] Protocol: `NODE_TYPE_DOOR`, `ACTUATOR_DOOR`, `CMD_CONFIGURE` + `DoorSetting`, `EVENT_DOOR_*` + `DoorEventData`
- [x] `DUCK_DOOR` variant (`DuckDoorMode`), always awake, 15s heartbeat, settings in flash
- [x] Hub: registers door nodes, LIST_NODES type `DUCK_DOOR`
- [x] API: `POST /door`, `POST /door/config`, `GET /door`, command reconciliation
- [ ] Dashboard: `NodeType.DUCK_DOOR`, `DoorControl` card (state, fault, open/close/stop, settings)
- [ ] Bench test: flash hub + `bramble_duck_door_v4_sx1262`, set limit polarity / open direction from the API


### 0. Bench bring-up (done)
- `AnalogInput`, `DcMotorDriver`, `LimitSwitch` HAL + `door_test.cpp`
  (`-DHARDWARE_VARIANT=DOORTEST`): serial console to drive, brake and coast,
  showing limits, current and 12V. Use it to settle limit polarity and the motor's
  real running and stall current.

### 1. HAL + door controller (no radio)
- HAL from increment 0. PWM soft-start later if needed.
- `src/util/door_controller.{h,cpp}`: non-blocking, with `update()` called from the loop.
  - States: `UNKNOWN, OPEN, CLOSED, OPENING, CLOSING, STOPPED, FAULT`
  - At boot, the state comes from the limit switches. Both limits active → FAULT.
  - Stop conditions:
    - target limit reached → brake ~100ms → coast
    - stall: current > threshold for N ms, after an inrush blanking window
    - travel timeout
    - the opposite limit asserting mid-travel
  - Fault reason is kept (`STALL`, `TIMEOUT`, `BOTH_LIMITS`, `WRONG_LIMIT`).
  - Closing stall: stop and report. Do not auto-retry until it has been tested on the door.
- Unit tests in `src/tests/` with mock motor, limits and current (each stop path, boot states).

### 2. DUCK_DOOR variant + LoRa control
- New `DUCK_DOOR` variant in CMake → `bramble_duck_door`, `src/modes/duck_door_mode.{h,cpp}`
  - Battery powered: follows the `IrrigationMode` sleep pattern. The PMU sleeps the node,
    with periodic wakes plus scheduled wakes for door events. On each wake it sends a
    heartbeat and polls the hub for queued commands. Manual open/close is therefore
    delayed by up to one wake interval. Stay awake for the whole move (limits, stall
    and timeout are checked in `update()`), then sleep again.
  - The driver is asleep in coast (IN1 = IN2 = low), and the limit pull-ups are 100k, so
    sleep current is dominated by the main board. Measure it on the bench.
- Protocol (`src/lora/message.h`):
  - `ACTUATOR_DOOR = 0x05`
  - reuse `CMD_TURN_ON` (open), `CMD_TURN_OFF` (close), `CMD_STOP`
  - new event range for `DOOR_OPENED / CLOSED / STOPPED / FAULT(reason)`, with
    peak current and travel time as event data
- `DoorConfigManager` (flash, like `CurtainConfigManager`, at its own sector):
  - motor parameters: rated current, stall current, inrush blanking ms
  - stall threshold derived from them (default: midpoint between rated and stall current,
    clamped below the hardware I_TRIP). If stall current exceeds I_TRIP, the driver
    regulates at I_TRIP, so a stall shows up as current held at I_TRIP.
  - travel timeout, limit polarity, wake interval
  - set at runtime from the hub, with no hard-coded test values
- Bench test: ribbon + bench supply + motor, with the limit switches pressed by hand.

### 3. Hub + dashboard
- Hub `LIST_NODES` currently maps `NODE_TYPE_ACTUATOR` → "GREENHOUSE", so a door node
  would be shown as a greenhouse. Add a hardware-type discriminator instead of
  inferring from the node role (check `plans/hardware_specialization.md` first).
- API: `POST /api/nodes/<address>/door {action: open|close|stop}` via `queue_send_actuator`.
  Add the door events to `api/event_types.py` and regenerate `eventTypes.ts`.
- Dashboard: a `DoorControl` card (based on `CurtainControl`) showing state, last
  move time and fault reason. Include a fault notification, because a door that
  didn't close at night is the case that matters.

### 4. Schedule (on the node)
- The node runs the schedule itself from its RTC, so the door still closes if the
  hub or LoRa link is down (keeping out predators is the main purpose).
- Config: open = sunrise + offset, close = sunset + offset (or fixed times), plus lat/lon
  for an on-node sunrise/sunset calculation (NOAA approximation). The hub pushes the config.
- Manual commands override until the next scheduled event.

## Open Questions
- Motor: Phidgets, model TBD. Rated and stall current come from its spec sheet; check that
  the board's VREF/I_TRIP (~1.5A) and 2A ADC full scale fit it.
- Acceptable manual-command latency, which sets the wake interval (battery life tradeoff).
- Limit switch type (NO/NC) on the existing switches.
