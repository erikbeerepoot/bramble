# Door power telemetry (supply voltage + motor current charts)

## Problem

The duck door panel shows **Peak current** and **Supply** as two static numbers
decoded from the single most recent door event (`DoorControl.tsx:339-345`,
`GET /api/nodes/<address>/door`). There is no history, so you cannot see the
battery sagging over a day or the motor drawing more current week over week.

Two things block charting today:

1. **The node only reports on state change.** `DuckDoorMode` sends a door event
   at boot, after a config change, on each move, and when the door is moved by
   hand (`duck_door_mode.cpp:68,85,289`). A door that sits closed all night
   reports nothing, so there are no voltage samples between moves.
2. **There is nowhere obvious to chart from.** The dashboard's charts are fed by
   `sensor_readings`, which is a fixed temperature/humidity table
   (`database.py:124`) — voltage and current do not fit it.

## Approach

Every door event already carries a freshly sampled `supply_millivolts`, so the
history is *almost* there — it is just sparse. Rather than add a parallel
metrics pipeline, emit periodic samples using the existing event payload and
read the series back out of `node_events`.

Note on the current series: the motor's IPROPI current mirror reads zero while
coasting (`duck_door_mode.cpp:107`), so a periodic current sample at rest is
always 0 and tells us nothing. The honest current series is therefore
**peak current per move**, one point per completed travel, while voltage is a
continuous line sampled on every event.

### Firmware

- `message.h`: add `EVENT_DOOR_TELEMETRY = 0x0207` — a periodic power sample,
  distinct from `EVENT_DOOR_STATUS` so the dashboard's activity feed can hide it.
- `duck_door_mode.cpp`: add a `TELEMETRY_INTERVAL_MS` (5 min) task that calls
  `sendDoorEvent(EVENT_DOOR_TELEMETRY)`. 288 samples/day/node.
- Sent `BEST_EFFORT`, not `RELIABLE`: a dropped sample leaves a gap in a chart,
  which is not worth a retry budget (moves stay `RELIABLE`).

### API

- `door.py`: add the telemetry code to `DOOR_EVENT_CODES` (so the status
  endpoint also keeps "Supply" fresh) and a `DOOR_MOVE_EVENT_CODES` set naming
  the events whose `peak_current_ma` describes a real move.
- `app.py`: `GET /api/nodes/<address>/door/history?hours=24` → decoded samples
  ascending by time, each with `timestamp`, `event_code`, `state`, `supply_mv`,
  `peak_current_ma`, `travel_ms`, and `is_move`.

### Dashboard

- `client.ts`: `getDoorHistory(address, hours)`, normalizing seconds→ms at the
  client boundary like `NodeDetail` already does.
- `DoorPowerChart.tsx`: Plotly, themed via `useChartTheme` like `SensorChart`.
  Supply voltage as a line; peak current as markers (one per move) on its own
  chart, since the units do not share an axis.
- `DoorControl.tsx`: render the charts under the status grid.
- `NodeDetail.tsx`: add `EVENT_DOOR_TELEMETRY` to `HIDDEN_EVENT_CODES` so the
  5-minute samples do not crowd out real activity in the feed.

## Follow-on: duck house temperature

The door node is already in the duck house, awake and powered, with a free I2C
header — so it reports duck house temperature too, rather than adding a second
node. `SensorMode` and `GreenhouseMode` already each had their own copy of the
probe/read/convert sequence, so the shared part was extracted instead of copied
a third time:

- `src/hal/environment_sensor.{h,cpp}` — settling delay, bus probe, fixed-point
  conversion, re-probe after a failed read. Optional everywhere: a node with
  nothing on the header logs at debug and skips the reading.
- `SensorMode`, `GreenhouseMode` and `DuckDoorMode` all read through it; each
  keeps its own policy (flash buffer + state machine, 60s cadence, transmit one
  record respectively).
- `NodeDetail` fetches sensor data for DUCK_DOOR nodes so the existing
  temperature/humidity charts apply.

## Status

- [x] Firmware: telemetry event code + periodic task
- [x] API: history endpoint
- [x] Dashboard: chart component + wiring
- [x] Builds: DUCK_DOOR (v4), SENSOR (v4 + v3/SX1276), GREENHOUSE (v4);
      dashboard `tsc` + `vite build`; `api/tests/test_door.py` 27 passed
- [x] Door firmware flashed and verified (RP2350 rev 3); node boots, registers,
      syncs RTC
- [ ] Confirm telemetry events land on the hub — blocked: the hub went
      unreachable (mDNS unresolvable, SSH refused) before the first 5-minute
      sample was due
- [ ] Wire a CHT832X to the door node's I2C header — the temperature path has
      not run against real hardware
- [ ] Eyeball the charts against real data
