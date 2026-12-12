# Duck Door Motor Board

Standalone 12V DC motor driver board for the duck house door. Connects to the
Bramble v4 main board over the existing 2x6 IDC ribbon (J7), same as the valve
indexer. Motor: 12V, < 2A stall. User already has limit switches.

Reference material: `schematics/bramble-duck-door/datasheets/` (TI datasheets +
rendered typical-application / land-pattern pages).
KiCad symbols: `schematics/bramble-duck-door/duck_door.kicad_sym` (project-local lib).

## Status

- [x] Schematic, layout, JLCPCB fab outputs (`jlcpcb/`)
- [x] Rev 1 boards received (2026-12-12)
- [ ] Bench bring-up with `DOORTEST` firmware: power, drive, limits, I_SENSE, VM_SENSE

## Increments

1. **Board** (this plan) — schematic + layout, bench-tested by toggling GPIOs.
2. **Firmware** — HAL, door controller, mode, hub/dashboard, schedule. See `plans/duck_door_firmware.md`.

## Driver

**DRV8251ADDAR** (LCSC C5218844, Extended). Drop-in alternate: **DRV8231ADDAR**
(C5218849) — identical pinout, 3.7A, 33V max.

- Footprint: `Package_SO:Texas_HTSOP-8-1EP_3.9x4.9mm_P1.27mm_EP2.95x4.9mm_Mask2.4x3.1mm_ThermalVias` (TI DDA0008, same land pattern in all three datasheets)
- DDA pinout: 1 IPROPI, 2 IN2, 3 IN1, 4 VREF, 5 VM, 6 OUT1, 7 GND (power), 8 OUT2, pad GND
- DRV8870 is **not** supported: pins 1 and 7 are swapped (GND / ISEN). TI's dual-footprint
  scheme exists (DRV8251A datasheet Fig 9-16/9-17) but buys no current headroom — DRV8251A
  is already the strongest part in this family. Bigger motors → separate board.

### Current sense and limit

- I_IPROPI = I_motor × 1575 µA/A (DRV8251A) / 1500 µA/A (DRV8231A)
- I_TRIP = VREF / (R_IPROPI × A_IPROPI); VREF 0–3.6V, keep V_IPROPI ≤ 3.0V
- R_IPROPI = 1.0kΩ → 1.575 V/A at the ADC (≈2A full scale at 3.3V)
- VREF from a 3V3 resistor divider (assembly-time trip point), e.g. ≈2.4V → ≈1.5A
- Optional 10nF on IPROPI (datasheet: if transients trip regulation)
- IPROPI reads 0 in coast (current recirculates through body diodes) — firmware only reads current while driving or braking

## Power (separate 12V input)

12V does **not** come from the main board. `+9V` ribbon pin is NC on this board.

| Function | Part | LCSC | Type |
|---|---|---|---|
| Reverse polarity P-FET (30V, 4.1A, Vgs ±20V, pinout 1=G 2=S 3=D verified) | HL3407A | C28646269 | Preferred |
| Gate clamp zener | BZT52C12 | C19077410 | Preferred |
| TVS on VM (15V standoff, uni) | SMBJ15A | C19077569 | Preferred |
| Bulk cap 100µF 35V (35V because TVS clamps ~24V) | RVT 100µF 35V 6.3x7.7 | C2836442 | Extended |
| VM ceramic 10µF 50V 1206 | — | C13585 | Basic |
| VM ceramic 100nF 50V 0603 | — | C14663 | Basic |

- GND joins main-board GND via ribbon; motor current returns through the 12V supply
- Optional: 12V sense divider → ADC

## J7 Ribbon Mapping

Matches existing firmware conventions in `src/board/bramble_v4_pins.h` (real RP2350B GPIO numbers):

| J7 pin | GPIO | Duck board signal | Notes |
|---|---|---|---|
| 1 | — | +3V3 | VREF divider, limit pull-ups |
| 2 | — | +9V | **NC** |
| 3 | 43 (ADC3) | spare | |
| 4 | 42 (ADC2) | VM_SENSE | optional 12V divider |
| 5 | 41 (ADC1) | spare | |
| 6 | 40 (ADC0) | I_SENSE | IPROPI node |
| 7 | 39 | LIMIT_OPEN | swapped vs. original plan; matches built board |
| 8 | 38 | IN2 | same pin as MOTOR_HI_2, PWM-capable |
| 9 | 37 | LIMIT_CLOSED | |
| 10 | 36 | IN1 | same pin as MOTOR_HI_1, PWM-capable |
| 11 | — | VDD | NC |
| 12 | — | GND | |

Driver IN pins have internal 100k pulldowns → motor off and driver asleep if the ribbon is unplugged.

## Limit Switch Inputs (x2)

- Pull-up to 3V3 (100k, high value limits sleep current if a switch rests closed), switch to GND
- RC filter + ESD at the connector: H3V3HD3U (C20615801, Preferred); SMF5.0A (C19077497) for more surge margin

## Connectors (all Extended — no Basic/Preferred connectors exist)

| Function | Part | LCSC | KiCad footprint |
|---|---|---|---|
| Ribbon | 2x6 2.54mm box header | C9136 (verify 2x6 — LCSC title says 2x5) | `Connector_IDC:IDC-Header_2x06_P2.54mm_Vertical` |
| 12V in, motor out | KF301-5.0-2P | C474881 | match 5.0mm pitch terminal |
| Limit switches | JST B2B-XH-A | C158012 | `Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical` |

## Misc

- Mounting holes, conformal-coat friendly (duck house = humid, dusty)
- Test points: VM, I_SENSE, OUT1, OUT2
- Layout: thermal vias in pad (tented/plugged), wide VM/OUT/GND, ceramics tight to VM pin

## Datasheet Errata Found

- DRV8251A Fig 9-16/9-17 label pins 2/3 as IN1/IN2 — pin tables say pin 2 = IN2, pin 3 = IN1 (trust tables)
- DRV8251A Table 9-1 claims I_TRIP 1.9A at 3.3V/1.5k — Eq. 3 gives 1.40A (trust equation)
- DRV8231A pin table says VM "4.5 to 48V" — actual limit 33V recommended / 35V abs max

## Open Questions

- Does the main board TPSM861253 accept 12V on `+9V`? If yes, a future option is to run the whole node from 12V.
- Limit switch connector: match what's on the existing switches.
