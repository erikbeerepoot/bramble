# Duck door scheduling, anchored to sunrise/sunset

## Goal

Open the duck door in the morning and close it at night without anyone touching
the dashboard, with times that follow the sun rather than the clock — "open 20
minutes after sunrise, close 30 minutes after sunset".

## Is the sun part hard?

No. Sunrise/sunset is a closed-form calculation from **latitude, longitude and
date** (NOAA solar position algorithm, ~30 lines, accurate to about a minute).
Variable day length is an output of that formula, not a special case.

What it is *not* derivable from is the timezone alone: a timezone implies a
coarse longitude and says nothing about latitude, which is what sets day length.
At this farm's latitude the day swings roughly 8h–16h across the year. So the
farm's coordinates have to be stored once. The hub is set to
`America/Vancouver`; nothing in `api/` stores a location today.

## What the existing code forces

Two constraints found in the current code, both of which shape the design:

1. **The PMU will not fire schedules for this node.** `DuckDoorMode::shouldSleep()`
   returns false, and `irrigation_mode.cpp:736-745` records why that matters —
   *"the PMU only fires schedules by cold-waking a sleeping node"*. The AC
   irrigation variant already solves it: it caches schedule entries locally and
   evaluates them itself against the RTC. The door node should reuse that
   pattern, not invent a second one.
2. **Schedules are stored in UTC.** The PMU RTC is synced to UTC from the hub
   heartbeat, and the dashboard converts local↔UTC at the client boundary
   (`client.ts:335-343`), with the noted caveat that entries "drift by an hour at
   DST boundaries until re-saved". Anything sun-anchored must be resolved to UTC
   before it reaches the node.

## Approach: hub resolves anchors, node fires them

The hub stores the *intent* ("sunrise + 20 min, daily") and resolves it to a
concrete UTC time once a day; the node stores and fires only concrete times.

This falls out of the two constraints above and has a useful side effect: because
the hub re-pushes every day, DST drift fixes itself for door schedules — the
problem `client.ts` documents for hand-entered irrigation schedules.

- **Location**: store latitude/longitude once (hub config). Needed once, by hand
  — there is no reliable way to infer latitude.
- **Solar math**: in the API. NOAA algorithm directly, or the `astral` package.
  Testable without hardware, unlike a firmware implementation.
- **Schedule model** (hub-side): `anchor` (absolute | sunrise | sunset),
  `offset_minutes` (signed), `action` (open | close), `days` mask, `enabled`.
- **Resolution job**: daily, plus on every edit. Computes tomorrow's times,
  pushes concrete UTC entries through the existing SET_SCHEDULE pipeline.
- **Node**: caches entries and fires them from `onLoop()`, exactly as
  `HARDWARE_IRRIGATION_AC` does.

### Trade-off, measured rather than guessed

If the hub stays down, the node keeps firing the last times it was given. How
stale those get depends on the date — computed for 49.25°N, −123.1°W:

| Date | Sunrise drift | After 7 missed days |
|---|---|---|
| Mid-March (equinox) | −2.1 min/day | −15 min |
| Mid-June (solstice) | +0.2 min/day | +2 min |
| Mid-December (solstice) | +0.5 min/day | +3 min |

So a missed push costs nothing, and a missed week costs at most a quarter of an
hour, in the shoulder seasons only. Near the solstices — including midwinter,
when closing on time matters most — the times barely move at all. This confirms
the hub-push approach is sound: the failure mode is a slow, bounded drift rather
than a door that stops working.

The door keeps operating either way, which matters more here than precision: a
door that fails to *close* is a predator problem, so the node must never stop
firing just because a refresh is late.

## Open design question

`PMU::ScheduleEntry` is valve-shaped — `hour`, `minute`, `duration` (run length
in seconds), `daysMask`, `valveId`. A door event is a state change, not a timed
run, so one of these has to happen:

- **(a) Reuse the entry with a door convention** — e.g. `valveId` carries the
  action (0 = close, 1 = open), `duration` unused. No protocol change, but the
  field names lie about their meaning.
- **(b) One entry per day with `duration` = seconds open** — "open at sunrise,
  close `duration` later" matches valve semantics exactly. But `duration` is
  `uint16_t`: 18h12m is the ceiling, which a midsummer day exceeds at high
  latitude. Fragile at exactly the time of year it must work.
- **(c) A door-specific schedule payload** — honest field names, costs a new
  message type and hub plumbing.

Recommend **(a)** for now: it ships on the existing pipeline, and the convention
is one comment in two places. Revisit if a third actuator type needs scheduling.

## Also worth deciding

- **Offsets**: ducks go in after dusk, so "close at sunset + 30 min" is likely
  the real requirement, not "at sunset". Offsets are in the model above.
- **Clamps**: optionally never open before a floor time or close after a ceiling,
  so a midsummer 04:50 sunrise does not open the door at 04:50.

## Status

- [x] Approach agreed: hub computes and pushes absolute times daily, missed
      pushes tolerated (drift table above)
- [ ] Resolve the open design question (schedule entry shape)
- [ ] Store farm latitude/longitude
- [ ] Solar time calculation + tests in the API
- [ ] Door schedule model, endpoints, resolution job
- [ ] Node-side schedule cache and firing (mirror HARDWARE_IRRIGATION_AC)
- [ ] Dashboard schedule editor on the door card
