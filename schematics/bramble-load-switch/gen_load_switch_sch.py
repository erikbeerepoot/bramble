#!/usr/bin/env python3
"""Generate the first-pass AC load switch I/O board schematic (KiCad 9).

Same generator pattern as gen_duck_door_sch.py: functional blocks are wired together;
net labels only where a signal leaves its block. Unwired pins get a short stub ending in
a label or power symbol. Per-channel blocks are generated in loops (8 channel positions,
4 ADE7953 meters with 2 current channels each, one MCP23S17 on the same SPI bus).

Design notes and part choices: plans/ac_load_switch.md.
"""
import math
import os
import re
import sys
import uuid

KICAD_SYM = '/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols/'
PROJECT_DIR = os.path.dirname(os.path.abspath(__file__)) + '/'
PROJECT = 'bramble_load_switch'
ROOT_UUID = str(uuid.uuid4())
GRID = 1.27
WIRED = ''  # pin is wired by hand in the circuit section
STUB_HORIZONTAL = 5.08
STUB_VERTICAL = 2.54
CHANNELS = range(1, 9)
ALWAYS_FITTED = (1, 2)  # minimum (portable) build; channels 3-8 are optional per build


def new_uuid():
    return str(uuid.uuid4())


def fmt(value):
    return ('%.2f' % value).rstrip('0').rstrip('.')


def snap(value):
    return round(value / GRID) * GRID


# ---------------------------------------------------------------------------
# Library symbol loading
# ---------------------------------------------------------------------------
def find_block(text, start):
    """Return the balanced s-expression starting at text[start] == '('."""
    depth = 0
    in_string = False
    i = start
    while i < len(text):
        ch = text[i]
        if in_string:
            if ch == '\\':
                i += 1
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
        i += 1
    raise ValueError('unbalanced')


LIB_SOURCES = {
    'Device': KICAD_SYM + 'Device.kicad_sym',
    'Transistor_FET': KICAD_SYM + 'Transistor_FET.kicad_sym',
    'Interface_Expansion': KICAD_SYM + 'Interface_Expansion.kicad_sym',
    'Regulator_Switching': KICAD_SYM + 'Regulator_Switching.kicad_sym',
    'Sensor': KICAD_SYM + 'Sensor.kicad_sym',
    'Connector_Generic': KICAD_SYM + 'Connector_Generic.kicad_sym',
    'Connector': KICAD_SYM + 'Connector.kicad_sym',
    'Mechanical': KICAD_SYM + 'Mechanical.kicad_sym',
    'power': KICAD_SYM + 'power.kicad_sym',
    'load_switch': PROJECT_DIR + 'load_switch.kicad_sym',
}

lib_cache = {}


def lib_symbol(lib_id):
    if lib_id not in lib_cache:
        lib, name = lib_id.split(':')
        text = open(LIB_SOURCES[lib]).read()
        index = text.find('(symbol "%s"' % name)
        if index < 0:
            raise KeyError(lib_id)
        block = find_block(text, index)
        if '(extends ' in block:
            sys.exit('%s is a derived symbol; use its base symbol' % lib_id)
        block = block.replace('(symbol "%s"' % name, '(symbol "%s"' % lib_id, 1)
        pins = {}
        for match in re.finditer(
                r'\(pin \w+ \w+\s*\(at ([-\d.]+) ([-\d.]+) (\d+)\).*?\(number "([^"]*)"',
                block, re.S):
            x, y, angle, number = match.groups()
            pins.setdefault(number, (float(x), float(y), int(angle)))
        lib_cache[lib_id] = (block, pins)
    return lib_cache[lib_id]


def transform(px, py, rotation, mirror, flip=False):
    """Library coords (y up) -> schematic offset (y down). Rotation is CCW.

    mirror flips left/right (KiCad "mirror y"); flip flips top/bottom ("mirror x").
    """
    if mirror:
        px = -px
    if flip:
        py = -py
    radians = math.radians(rotation)
    rx = px * math.cos(radians) - py * math.sin(radians)
    ry = px * math.sin(radians) + py * math.cos(radians)
    return round(rx, 2), round(-ry, 2)


def outward_direction(pin_angle, rotation, mirror, flip=False):
    """Direction (degrees, CCW, 0 = right) pointing away from the symbol body."""
    angle = pin_angle
    if mirror:
        angle = (180 - angle) % 360
    if flip:
        angle = (360 - angle) % 360
    return (angle + 180 + rotation) % 360


# ---------------------------------------------------------------------------
# Schematic items
# ---------------------------------------------------------------------------
items = []
counters = {'#PWR': 0, '#FLG': 0}


def prop(name, value, x, y, hide=False, justify=None, angle=0):
    effects = '(font (size 1.27 1.27))'
    if justify:
        effects += ' (justify %s)' % justify
    if hide:
        effects += ' (hide yes)'
    return ('\t\t(property "%s" "%s" (at %s %s %d) (effects %s))\n'
            % (name, value, fmt(x), fmt(y), angle, effects))


def instance_footer(reference):
    return ('\t\t(instances (project "%s" (path "/%s" (reference "%s") (unit 1))))\n\t)\n'
            % (PROJECT, ROOT_UUID, reference))


def wire(x1, y1, x2, y2):
    items.append('\t(wire (pts (xy %s %s) (xy %s %s)) (stroke (width 0) (type default)) (uuid "%s"))\n'
                 % (fmt(x1), fmt(y1), fmt(x2), fmt(y2), new_uuid()))


def label(net, x, y, direction, vertical=False):
    # Vertical stubs get horizontal labels reading to the right (unless vertical).
    angle = direction if (vertical or direction in (0, 180)) else 0
    justify = 'left' if angle == 0 else 'right'
    items.append('\t(label "%s" (at %s %s %d) (effects (font (size 1.27 1.27)) (justify %s bottom)) (uuid "%s"))\n'
                 % (net, fmt(x), fmt(y), angle, justify, new_uuid()))


def power_symbol(lib_id, x, y, direction):
    lib_symbol(lib_id)
    points_down = lib_id == 'power:GND'
    text_x, text_y = x, y
    if direction in (0, 180):
        # Horizontal stub: the symbol continues the stub (GND points along it, supplies too).
        if points_down:
            rotation = 90 if direction == 0 else 270
        else:
            rotation = 270 if direction == 0 else 90
        text_x = x + (1.27 if direction == 0 else -1.27)
        text_y = y - 2.54
    else:
        # GND hangs down, supplies point up — unless the stub goes the other way.
        if points_down:
            rotation = 180 if direction == 90 else 0
        else:
            rotation = 180 if direction == 270 else 0
        text_y = y + 3.81 if (points_down != (rotation == 180)) else y - 3.81
    counters['#PWR'] += 1
    reference = '#PWR%03d' % counters['#PWR']
    value = lib_id.split(':')[1]
    text = ('\t(symbol (lib_id "%s") (at %s %s %d) (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "%s")\n'
            % (lib_id, fmt(x), fmt(y), rotation, new_uuid()))
    text += prop('Reference', reference, x, y, hide=True)
    text += prop('Value', value, text_x, text_y, angle=(360 - rotation) % 360 if rotation in (90, 270) else 0)
    text += prop('Footprint', '', x, y, hide=True)
    text += prop('Datasheet', '', x, y, hide=True)
    text += '\t\t(pin "1" (uuid "%s"))\n' % new_uuid()
    text += instance_footer(reference)
    items.append(text)


def no_connect(x, y):
    items.append('\t(no_connect (at %s %s) (uuid "%s"))\n' % (fmt(x), fmt(y), new_uuid()))


POWER_NETS = {'GND': 'power:GND', '+3V3': 'power:+3V3'}
placed_points = set()


def place(lib_id, reference, value, x, y, nets, footprint='', lcsc='', note='',
          dnp=False, rotation=0, mirror=False, flip=False, reference_at=None, value_at=None,
          justify=None, hide_value=False, hide_reference=False, vertical_labels=False, in_bom=True,
          fields=None):
    """Place a symbol; each pin gets a wire stub ending in a label/power symbol.

    fields: extra hidden fields (e.g. Channel / Populate for the depopulatable channels).
    """
    x, y = snap(x), snap(y)
    block, pins = lib_symbol(lib_id)
    mirror_text = ' (mirror y)' if mirror else (' (mirror x)' if flip else '')
    text = ('\t(symbol (lib_id "%s") (at %s %s %d)%s (unit 1) (exclude_from_sim no) (in_bom %s) (on_board yes) (dnp %s) (uuid "%s")\n'
            % (lib_id, fmt(x), fmt(y), rotation, mirror_text, 'yes' if in_bom else 'no', 'yes' if dnp else 'no', new_uuid()))
    # Default field placement: to the right of a vertical two-terminal part.
    reference_x, reference_y = reference_at if reference_at else (3.81, -1.27)
    value_x, value_y = value_at if value_at else (3.81, 1.27)
    field_justify = justify if justify else ('left' if not reference_at else None)
    hidden = reference.startswith('#') or hide_reference
    field_angle = (360 - rotation) % 360 if rotation in (90, 270) else 0
    text += prop('Reference', reference, x + reference_x, y + reference_y, hide=hidden, justify=field_justify,
                 angle=field_angle)
    text += prop('Value', value, x + value_x, y + value_y, hide=hide_value, justify=field_justify,
                 angle=field_angle)
    text += prop('Footprint', footprint, x, y, hide=True)
    text += prop('Datasheet', '', x, y, hide=True)
    if not hidden:
        text += prop('LCSC', lcsc, x, y, hide=True)
    elif lcsc:
        text += prop('LCSC', lcsc, x, y, hide=True)
    if note:
        text += prop('Note', note, x, y, hide=True)
    for name, field_value in (fields or {}).items():
        text += prop(name, field_value, x, y, hide=True)
    for number in pins:
        text += '\t\t(pin "%s" (uuid "%s"))\n' % (number, new_uuid())
    text += instance_footer(reference)
    items.append(text)

    missing = set(pins) - set(nets)
    if missing:
        sys.exit('%s: unassigned pins %s' % (reference, sorted(missing)))
    positions = {}
    for number, net in nets.items():
        if number not in pins:
            sys.exit('%s has no pin %s' % (reference, number))
        px, py, angle = pins[number]
        dx, dy = transform(px, py, rotation, mirror, flip)
        pin_x, pin_y = round(x + dx, 2), round(y + dy, 2)
        positions[number] = (pin_x, pin_y)
        if net == WIRED:
            continue
        if (pin_x, pin_y) in placed_points:
            continue  # stacked pin (e.g. exposed pad under GND pin)
        placed_points.add((pin_x, pin_y))
        if net is None:
            no_connect(pin_x, pin_y)
            continue
        direction = outward_direction(angle, rotation, mirror, flip)
        length = STUB_HORIZONTAL if direction in (0, 180) else STUB_VERTICAL
        end_x = round(pin_x + length * math.cos(math.radians(direction)), 2)
        end_y = round(pin_y - length * math.sin(math.radians(direction)), 2)
        wire(pin_x, pin_y, end_x, end_y)
        if net in POWER_NETS:
            power_symbol(POWER_NETS[net], end_x, end_y, direction)
        else:
            label(net, end_x, end_y, direction, vertical=vertical_labels)
    return positions


def wire_path(*points):
    """Orthogonal wire through the given points (pin positions or vertices)."""
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        if abs(x1 - x2) > 0.001 and abs(y1 - y2) > 0.001:
            sys.exit('diagonal wire %s -> %s' % ((x1, y1), (x2, y2)))
        wire(x1, y1, x2, y2)


def junction(point):
    items.append('\t(junction (at %s %s) (diameter 0) (color 0 0 0 0) (uuid "%s"))\n'
                 % (fmt(point[0]), fmt(point[1]), new_uuid()))


def wire_label(net, point, direction=0):
    """Net label on a wire vertex."""
    label(net, point[0], point[1], direction)


def note_text(text, x, y, size=1.27):
    escaped = text.replace('"', '\\"').replace('\n', '\\n')
    items.append('\t(text "%s" (exclude_from_sim no) (at %s %s 0) (effects (font (size %s %s)) (justify left top)) (uuid "%s"))\n'
                 % (escaped, fmt(x), fmt(y), fmt(size), fmt(size), new_uuid()))


def power_flag(net, x, y, rotation=0):
    counters['#FLG'] += 1
    return place('power:PWR_FLAG', '#FLG%02d' % counters['#FLG'], 'PWR_FLAG', x, y, {'1': net},
                 reference_at=(0, -3.81), value_at=(0, -3.81), rotation=rotation, hide_value=True)


def block(title, x1, y1, x2, y2, lines=()):
    """Dashed frame with a bold header and optional calculation lines."""
    items.append('\t(rectangle (start %s %s) (end %s %s) (stroke (width 0.254) (type dash)) (fill (type none)) (uuid "%s"))\n'
                 % (fmt(x1), fmt(y1), fmt(x2), fmt(y2), new_uuid()))
    items.append('\t(text "%s" (exclude_from_sim no) (at %s %s 0) (effects (font (size 2 2) (thickness 0.4) (bold yes)) (justify left top)) (uuid "%s"))\n'
                 % (title, fmt(x1 + 2.54), fmt(y1 + 2.54), new_uuid()))
    if lines:
        note_text('\n'.join(lines), x1 + 2.54, y1 + 6.35)


# ---------------------------------------------------------------------------
# Footprints
# ---------------------------------------------------------------------------
FP_R0603 = 'Resistor_SMD:R_0603_1608Metric'
FP_R1206 = 'Resistor_SMD:R_1206_3216Metric'
FP_C0603 = 'Capacitor_SMD:C_0603_1608Metric'
FP_C0805 = 'Capacitor_SMD:C_0805_2012Metric'
FP_C1206 = 'Capacitor_SMD:C_1206_3216Metric'
FP_CP_RADIAL = 'Capacitor_THT:CP_Radial_D8.0mm_P3.50mm'
FP_SMA = 'Diode_SMD:D_SMA'
FP_SMB = 'Diode_SMD:D_SMB'
FP_SOD123 = 'Diode_SMD:D_SOD-123'
FP_SOD323 = 'Diode_SMD:D_SOD-323'
FP_LED = 'LED_SMD:LED_0603_1608Metric'
FP_SOT23 = 'Package_TO_SOT_SMD:SOT-23'
FP_SOT223 = 'Package_TO_SOT_SMD:SOT-223-3_TabPin2'
FP_TSOT23_6 = 'Package_TO_SOT_SMD:TSOT-23-6'
FP_INDUCTOR = 'Inductor_SMD:L_Sunlord_SWPA6045S'
FP_FUSE_1206 = 'Fuse:Fuse_1206_3216Metric'
FP_SSOP28 = 'Package_SO:SSOP-28_5.3x10.2mm_P0.65mm'
FP_LFCSP28 = 'Package_CSP:LFCSP-28-1EP_5x5mm_P0.5mm_EP3.14x3.14mm'
FP_CRYSTAL = 'Crystal:Crystal_SMD_HC49-SD'
FP_IDC = 'Connector_IDC:IDC-Header_2x06_P2.54mm_Vertical'
FP_PLUGGABLE = 'Connector_Phoenix_MSTB:PhoenixContact_MSTBA_2,5_2-G-5,08_1x02_P5.08mm_Horizontal'
FP_MAINS_TERMINAL = 'TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2-5.08_1x02_P5.08mm_Horizontal'
FP_FUSE = 'Fuse:Fuse_Littelfuse_372_D8.50mm'  # TR5 body, same as the 370 series
FP_TP = 'TestPoint:TestPoint_Pad_D1.5mm'
FP_HOLE = 'MountingHole:MountingHole_3.5mm_Pad'  # matches Bramble main board

CONNECTOR_FIELDS = {'reference_at': (0, -3.81), 'value_at': (0, 6.35)}
PLUGGABLE_LCSC = 'C441204'
PLUGGABLE_NOTE = 'KF2EDGR-5.08-2P header, 300V 15A; mating plug KF2EDGK-5.08-2P'


def resistor(reference, value, lcsc, x, y, top, bottom, horizontal=False, footprint=FP_R0603, **kwargs):
    if horizontal and 'reference_at' not in kwargs:
        kwargs.update(reference_at=(-2.54, -2.54), value_at=(2.54, -2.54))
    if horizontal:
        # Rotated 90: pin 1 left, pin 2 right.
        return place('Device:R_US', reference, value, x, y, {'1': top, '2': bottom}, footprint, lcsc,
                     rotation=90, **kwargs)
    return place('Device:R_US', reference, value, x, y, {'1': top, '2': bottom}, footprint, lcsc, **kwargs)


def capacitor(reference, value, lcsc, x, y, top, bottom, footprint=FP_C0603, **kwargs):
    return place('Device:C', reference, value, x, y, {'1': top, '2': bottom}, footprint, lcsc, **kwargs)


def diode(reference, value, lcsc, footprint, x, y, cathode, anode, note='', lib_id='Device:D_Zener',
          cathode_up=True, **kwargs):
    # Rotated 270: cathode up, anode down. Rotated 90: anode up, cathode down.
    return place(lib_id, reference, value, x, y, {'1': cathode, '2': anode}, footprint, lcsc,
                 note=note, rotation=270 if cathode_up else 90, reference_at=(2.54, -1.27),
                 value_at=(2.54, 1.27), justify='left', **kwargs)


def connector(reference, value, x, y, pin1, pin2, footprint, lcsc, note, facing_right=True, flip=False,
              **kwargs):
    # Connectors facing left sit above other wiring; keep their fields on top.
    fields = CONNECTOR_FIELDS if facing_right else {'reference_at': (0, -6.35), 'value_at': (0, -3.81)}
    return place('Connector_Generic:Conn_01x02', reference, value, x, y, {'1': pin1, '2': pin2},
                 footprint, lcsc, note=note, mirror=facing_right, flip=flip, **fields, **kwargs)


def channel_fields(channel):
    """Hidden fields that let a BOM filter drop unused channel positions."""
    return {'Channel': str(channel),
            'Populate': 'always' if channel in ALWAYS_FITTED else 'optional (fit per build)'}


def chip_fields(chip):
    """ADE7953 chip k meters channels 2k-1 (current channel A) and 2k (current channel B)."""
    channels = (2 * chip - 1, 2 * chip)
    return {'Channel': '%d-%d' % channels,
            'Populate': 'always' if channels[0] in ALWAYS_FITTED else 'optional (fit per build)'}


# ---------------------------------------------------------------------------
# Circuit
# ---------------------------------------------------------------------------
# --- Coil supply input + protection (duck door topology, parts re-rated for 30V) ---
block('COIL SUPPLY INPUT & PROTECTION', 15.24, 20.32, 134.62, 80.01,
      ['V_COIL = 12 V standard (24 V option); all parts rated for 30 V + TVS clamp',
       '8 coils x 0.5 A = 4 A max'])
RAIL_Y = 43.18
j2 = connector('J2', 'V_COIL_IN', 25.4, RAIL_Y, WIRED, WIRED, FP_PLUGGABLE, PLUGGABLE_LCSC, PLUGGABLE_NOTE)
j2_ground = (38.1, 45.72)
wire_path(j2['2'], j2_ground, (38.1, 50.8))
power_symbol('power:GND', 38.1, 50.8, 270)
power_flag(WIRED, j2_ground[0], j2_ground[1], rotation=270)
# Rotated 90: drain left, source right, gate down.
q1 = place('Transistor_FET:Q_PMOS_GDS', 'Q1', 'DMP6023LE', 50.8, 45.72,
           {'1': WIRED, '2': WIRED, '3': WIRED}, FP_SOT223, 'C154901',
           note='-60V 7A, Vgs +/-20V, 35 mOhm @ -4.5V, 1=G 2=D 3=S (datasheets/DMP6023LE.pdf)', rotation=90,
           reference_at=(0, -8.89), value_at=(0, -6.35))
d2 = diode('D2', 'BZT52C12', 'C19077410', FP_SOD123, 63.5, 50.8, WIRED, WIRED,
           note='Vgs clamp: -12 V at 24-45 V in, 0.33 mA max through R1')
r1 = resistor('R1', '100k', 'C25803', 73.66, 62.23, WIRED, 'GND')
wire_path(j2['1'], (38.1, RAIL_Y), q1['2'])
wire_label('VIN', (38.1, RAIL_Y))
gate_node = (63.5, 58.42)
wire_path(q1['1'], (50.8, 58.42), gate_node, r1['1'])
wire_path(d2['2'], gate_node)
junction(gate_node)
wire_label('GATE', (53.34, 58.42))

# Bulk + TVS on the protected rail, set apart from the FET.
note_text('BULK / TVS', 91.44, 33.02)
d1 = diode('D1', 'SMBJ28A', 'C113997', FP_SMB, 93.98, 46.99, WIRED, 'GND',
           note='28V standoff (24V PSU trims to 28.8V), Vc 45.4V max')
c1 = place('Device:C_Polarized', 'C1', '100uF 63V', 109.22, 46.99, {'1': WIRED, '2': 'GND'}, FP_CP_RADIAL,
           'C19270694', note='8x12 radial, 1.3A ripple')
flag_coil = power_flag(WIRED, 119.38, RAIL_Y)
rail = [q1['3'], (63.5, RAIL_Y), d1['1'], c1['1'], flag_coil['1'], (127, RAIL_Y)]
wire_path(*rail)
for point in rail[1:-1]:
    junction(point)
wire_path(d2['1'], (63.5, RAIL_Y))
wire_label('V_COIL', rail[-1])
capacitor('C2', '4.7uF 50V', 'C29823', 99.06, 67.31, 'V_COIL', 'GND', footprint=FP_C1206)
capacitor('C3', '100nF 50V', 'C14663', 114.3, 67.31, 'V_COIL', 'GND')

# --- Coil supply sense ---------------------------------------------------------
block('V_COIL SENSE', 139.7, 20.32, 205.74, 80.01,
      ['V_COIL_SENSE = V_COIL x 100k / 1.1M',
       '1.09 V @ 12 V, 2.18 V @ 24 V, 2.73 V @ 30 V',
       'Full scale 3.3 V = 36.3 V; at the 45 V',
       'TVS clamp the ADC clamp sees < 2 uA'])
r2 = resistor('R2', '1M', 'C22935', 154.94, 46.99, 'V_COIL', WIRED)
r3 = resistor('R3', '100k', 'C25803', 154.94, 59.69, WIRED, 'GND')
c4 = capacitor('C4', '100nF', 'C14663', 165.1, 57.15, WIRED, 'GND')
sense_node = (154.94, 53.34)
wire_path(r2['2'], sense_node, r3['1'])
wire_path(sense_node, c4['1'], (177.8, 53.34))
junction(sense_node)
junction(c4['1'])
wire_label('V_COIL_SENSE', (177.8, 53.34))

# --- Ribbon to main board -----------------------------------------------------
block('MAIN BOARD RIBBON (J7)', 210.82, 20.32, 276.86, 80.01,
      ['SPI pins follow the SPI0 pin mux; pin 2 = 5 V to Bramble +9V/MAIN_SUPPLY', 'VDD and spare NC'])
place('Connector_Generic:Conn_02x06_Odd_Even', 'J1', 'J7_RIBBON', 241.3, 50.8,
      {'1': '+3V3', '2': 'BRAMBLE_5V', '3': 'V_COIL_SENSE', '4': None, '5': 'METER_ZX', '6': 'METER_IRQ',
       '7': 'SPI_MOSI', '8': 'SPI_SCK', '9': 'EXPANDER_CS', '10': 'SPI_MISO', '11': None, '12': 'GND'},
      FP_IDC, 'C9136', note='2x6 box header, same as duck door', reference_at=(1.27, -8.89),
      value_at=(1.27, 11.43))
power_flag('+3V3', 264.16, 71.12)

# --- SPI bus support -------------------------------------------------------------
block('SPI BUS', 281.94, 20.32, 528.32, 80.01,
      ['One SPI bus: MCP23S17 (EXPANDER_CS from the ribbon) + 4x ADE7953 (METER_CS_1-4 from expander port B)',
       'CS pull-ups always fitted: every meter is deselected while the expander is still all-inputs',
       'METER_RESET pulled low: meters held in reset until firmware drives GPB4 high',
       'ADE7953 IRQ is push-pull (Table 1 logic outputs) -> diode-OR (B5819WS) into one pull-up'])
resistor('R4', '100k', 'C25803', 294.64, 55.88, '+3V3', 'SPI_MISO', note='idle level when nothing selected')
resistor('R5', '10k', 'C25804', 309.88, 55.88, '+3V3', 'METER_IRQ', note='diode-OR pull-up')
resistor('R6', '10k', 'C25804', 325.12, 55.88, 'METER_RESET', 'GND', note='meters in reset until GPB4 = 1')
resistor('R8', '10k', 'C25804', 340.36, 55.88, '+3V3', 'EXPANDER_CS', note='expander deselected if ribbon unplugged')
for chip in range(1, 5):
    resistor('R9%d' % chip, '10k', 'C25804', 355.6 + (chip - 1) * 15.24, 55.88, '+3V3', 'METER_CS_%d' % chip,
             note='always fitted, also for unfitted meter positions')
capacitor('C6', '10uF', 'C15850', 421.64, 55.88, '+3V3', 'GND', footprint=FP_C0805, note='3V3 bulk at J1')


# --- Metering: current front end ---------------------------------------------------
def current_front_end(channel, ox, ys):
    """CT -> centre-tapped burden + clamp -> 1k/33nF on each leg (ADE7953 Figure 35)."""
    fields = channel_fields(channel)
    yneg = ys + 17.78
    j = connector('J1%d' % channel, 'CT%d' % channel, ox + 10.16, ys, WIRED, WIRED, FP_PLUGGABLE,
                  PLUGGABLE_LCSC, PLUGGABLE_NOTE + '; SCT-013-000 100A:50mA', fields=fields)
    burden_top = resistor('R1%d' % channel, '5.1', 'C25197', ox + 30.48, ys + 3.81, WIRED, WIRED,
                          note='burden half; 2 x 5.1R = 10.2R', fields=fields)
    burden_bottom = resistor('R2%d' % channel, '5.1', 'C25197', ox + 30.48, ys + 13.97, WIRED, WIRED,
                             note='burden half', fields=fields)
    clamp_a = diode('D2%d' % channel, '1N4148WS', 'C2128', FP_SOD323, ox + 43.18, ys + 3.81, WIRED, WIRED,
                    lib_id='Device:D', note='burden clamp', fields=fields)
    clamp_b = diode('D3%d' % channel, '1N4148WS', 'C2128', FP_SOD323, ox + 53.34, ys + 3.81, WIRED, WIRED,
                    lib_id='Device:D', cathode_up=False, note='burden clamp', fields=fields)
    r_p = resistor('R3%d' % channel, '1k', 'C21190', ox + 81.28, ys, WIRED, WIRED, horizontal=True, fields=fields)
    c_p = capacitor('C1%d' % channel, '33nF', 'C21117', ox + 91.44, ys + 3.81, WIRED, 'GND', fields=fields)
    r_n = resistor('R4%d' % channel, '1k', 'C21190', ox + 81.28, yneg, WIRED, WIRED, horizontal=True,
                   fields=fields)
    c_n = capacitor('C2%d' % channel, '33nF', 'C21117', ox + 91.44, yneg + 3.81, WIRED, 'GND', fields=fields)
    positive = [j['1'], burden_top['1'], clamp_a['1'], clamp_b['2'], (ox + 58.42, ys), r_p['1']]
    wire_path(*positive)
    for point in positive[1:4]:
        junction(point)
    wire_label('CURRENT_%d_POSITIVE' % channel, (ox + 58.42, ys))
    negative = [j['2'], (ox + 20.32, ys + 2.54), (ox + 20.32, yneg), burden_bottom['2'], (ox + 43.18, yneg),
                (ox + 53.34, yneg), (ox + 58.42, yneg), r_n['1']]
    wire_path(*negative)
    wire_path(clamp_a['2'], (ox + 43.18, yneg))
    wire_path(clamp_b['1'], (ox + 53.34, yneg))
    junction(burden_bottom['2'])
    junction((ox + 43.18, yneg))
    junction((ox + 53.34, yneg))
    wire_label('CURRENT_%d_NEGATIVE' % channel, (ox + 58.42, yneg))
    centre = (burden_top['2'][0], round((burden_top['2'][1] + burden_bottom['1'][1]) / 2, 2))
    wire_path(burden_top['2'], centre, burden_bottom['1'])
    wire_path(centre, (ox + 35.56, centre[1]))
    junction(centre)
    power_symbol('power:GND', ox + 35.56, centre[1], 0)
    wire_path(r_p['2'], c_p['1'], (ox + 93.98, ys))
    junction(c_p['1'])
    wire_label('METER_%d_IP' % channel, (ox + 93.98, ys))
    wire_path(r_n['2'], c_n['1'], (ox + 93.98, yneg))
    junction(c_n['1'])
    wire_label('METER_%d_IN' % channel, (ox + 93.98, yneg))


def filtered_input(reference, cap_reference, source, output, ox, y, fields):
    """1k/33nF from a source net (stub label or GND) to a labelled output."""
    r = resistor(reference, '1k', 'C21190', ox + 81.28, y, source, WIRED, horizontal=True, fields=fields)
    c = capacitor(cap_reference, '33nF', 'C21117', ox + 91.44, y + 3.81, WIRED, 'GND', fields=fields)
    wire_path(r['2'], c['1'], (ox + 93.98, y))
    junction(c['1'])
    wire_label(output, (ox + 93.98, y))


def meter_chip(chip, ox, oy):
    """ADE7953 k: current channel A = channel 2k-1, B = channel 2k; shared voltage sense."""
    channel_a, channel_b = 2 * chip - 1, 2 * chip
    fields = chip_fields(chip)
    block('METER %d (CH%d + CH%d)' % (chip, channel_a, channel_b), ox, oy, ox + 254, oy + 119.38,
          ['Current channel A = CH%d, B = CH%d, PGA 2 on both; voltage PGA 2%s'
           % (channel_a, channel_b, '' if chip == 1 else '   [optional]')])
    current_front_end(channel_a, ox, oy + 15.24)
    current_front_end(channel_b, ox, oy + 48.26)
    filtered_input('R7%d' % chip, 'C3%d' % chip, 'VOLTAGE_SENSE', 'METER_%d_VP' % chip, ox, oy + 81.28, fields)
    filtered_input('R8%d' % chip, 'C4%d' % chip, 'GND', 'METER_%d_VN' % chip, ox, oy + 99.06, fields)

    cx, cy = ox + 152.4, oy + 55.88
    nets = {'2': 'METER_RESET', '5': 'METER_%d_IP' % channel_a, '6': 'METER_%d_IN' % channel_a,
            '9': 'METER_%d_IP' % channel_b, '10': 'METER_%d_IN' % channel_b,
            '11': 'METER_%d_VN' % chip, '12': 'METER_%d_VP' % chip, '7': '+3V3', '8': '+3V3', '14': 'GND',
            '17': '+3V3', '4': 'GND', '16': 'GND', '29': 'GND',
            '3': 'METER_%d_VINTD' % chip, '15': 'METER_%d_VINTA' % chip,
            '1': 'METER_ZX' if chip == 1 else None, '20': None, '21': None,
            '28': 'METER_CS_%d' % chip, '27': 'SPI_MOSI', '26': 'SPI_MISO', '25': 'SPI_SCK',
            '23': None, '24': None, '22': WIRED, '13': 'METER_%d_REF' % chip, '19': WIRED, '18': WIRED}
    u = place('Sensor:ADE7953xCP', 'U%d' % chip, 'ADE7953ACPZ-RL', cx, cy, nets, FP_LFCSP28, 'C515890',
              note='SPI (CS low at first access), lock with CONFIG.COMM_LOCK', reference_at=(-10.16, -27.94),
              value_at=(5.08, -27.94), justify='left', vertical_labels=True, fields=fields)
    irq = place('Device:D_Schottky', 'D1%d' % chip, 'B5819WS', cx + 22.86, u['22'][1],
                {'1': WIRED, '2': 'METER_IRQ'}, FP_SOD323, 'C64886', note='IRQ diode-OR (IRQ is push-pull)',
                reference_at=(0, -5.08), value_at=(0, -2.54), justify=None, fields=fields)
    wire_path(u['22'], irq['1'])
    # Crystal: CLKOUT -> top, CLKIN -> bottom. Load caps 2 x (CL 18pF - ~4.5pF stray) = 27pF.
    crystal = place('Device:Crystal', 'Y%d' % chip, '3.579545MHz', cx + 25.4, cy + 19.05,
                    {'1': WIRED, '2': WIRED}, FP_CRYSTAL, 'C1985314',
                    note='ABLS-3.579545MHZ-B4-T, 18pF CL, ESR 180R (<= 200R)', rotation=90,
                    reference_at=(-1.27, 7.62), value_at=(-1.27, 10.16), justify='left', fields=fields)
    load_top = place('Device:C', 'C13%d' % chip, '27pF', cx + 33.02, crystal['2'][1], {'1': WIRED, '2': 'GND'},
                     FP_C0603, 'C107045', rotation=90, reference_at=(0, -2.54), value_at=(0, -2.54),
                     hide_value=True, fields=fields)
    load_bottom = place('Device:C', 'C14%d' % chip, '27pF', cx + 33.02, crystal['1'][1], {'1': WIRED, '2': 'GND'},
                        FP_C0603, 'C107045', rotation=90, reference_at=(0, 2.54), value_at=(0, 2.54),
                        hide_value=True, fields=fields)
    wire_path(u['19'], (cx + 20.32, u['19'][1]), (cx + 20.32, crystal['2'][1]), crystal['2'], load_top['1'])
    wire_path(u['18'], (cx + 17.78, u['18'][1]), (cx + 17.78, crystal['1'][1]), crystal['1'], load_bottom['1'])
    junction(crystal['2'])
    junction(crystal['1'])
    # Decoupling per datasheet Table 5: VDD 10u||100n, VINTA / VINTD / REF 4.7u||100n each.
    decoupling = [('+3V3', '10uF', 'C15850', FP_C0805), ('+3V3', '100nF', 'C14663', FP_C0603),
                  ('METER_%d_VINTA' % chip, '4.7uF', 'C1779', FP_C0805), ('METER_%d_VINTA' % chip, '100nF', 'C14663', FP_C0603),
                  ('METER_%d_VINTD' % chip, '4.7uF', 'C1779', FP_C0805), ('METER_%d_VINTD' % chip, '100nF', 'C14663', FP_C0603),
                  ('METER_%d_REF' % chip, '4.7uF', 'C1779', FP_C0805), ('METER_%d_REF' % chip, '100nF', 'C14663', FP_C0603)]
    for index, (net, value, lcsc, footprint) in enumerate(decoupling):
        place('Device:C', 'C%d%d' % (5 + index, chip), value, cx + 33.02 + index * 8.89, cy - 12.7,
              {'1': net, '2': 'GND'}, footprint, lcsc, vertical_labels=True, fields=fields,
              reference_at=(1.27, 6.35), value_at=(1.27, 8.89))


for chip in range(1, 5):
    column, row = (chip - 1) % 2, (chip - 1) // 2
    meter_chip(chip, 15.24 + column * 259.08, 91.44 + row * 124.46)

# --- SPI expander -----------------------------------------------------------------
EXPANDER_X, EXPANDER_Y = 543.56, 20.32
block('SPI EXPANDER', EXPANDER_X, EXPANDER_Y, EXPANDER_X + 147.32, EXPANDER_Y + 104.14,
      ['MCP23S17, hardware address 0 (A2..A0 = GND; HAEN off at reset)',
       'Port A = coil gates only. Port B = meter CS + RESET + spares only.',
       'Power-up: all pins inputs, no pull-ups -> gates low (100k), CS high (10k), RESET low (10k)'])
ux, uy = EXPANDER_X + 73.66, EXPANDER_Y + 60.96
port_b = ['METER_CS_1', 'METER_CS_2', 'METER_CS_3', 'METER_CS_4', 'METER_RESET',
          'EXPANDER_SPARE_1', 'EXPANDER_SPARE_2', 'EXPANDER_SPARE_3']
expander_nets = {'11': 'EXPANDER_CS', '12': 'SPI_SCK', '13': 'SPI_MOSI', '14': 'SPI_MISO', '19': None, '20': None,
                 '18': 'EXPANDER_RESET', '15': WIRED, '16': WIRED, '17': WIRED, '9': '+3V3', '10': 'GND'}
expander_nets.update({str(1 + index): net for index, net in enumerate(port_b)})
expander_nets.update({str(21 + index): 'COIL_DRIVE_%d' % (index + 1) for index in range(8)})
expander = place('Interface_Expansion:MCP23S17_SS', 'U5', 'MCP23S17T-E/SS', ux, uy, expander_nets,
                 FP_SSOP28, 'C128577', reference_at=(3.81, -31.75), value_at=(3.81, 31.75))
address_bus_x = ux - 22.86
for pin in ('17', '16', '15'):
    wire_path(expander[pin], (address_bus_x, expander[pin][1]))
wire_path((address_bus_x, expander['17'][1]), (address_bus_x, expander['16'][1]),
          (address_bus_x, expander['15'][1]), (address_bus_x, expander['15'][1] + 2.54))
junction((address_bus_x, expander['16'][1]))
power_symbol('power:GND', address_bus_x, expander['15'][1] + 2.54, 270)
resistor('R7', '10k', 'C25804', EXPANDER_X + 12.7, EXPANDER_Y + 55.88, '+3V3', 'EXPANDER_RESET',
         note='MCP23S17 RESET has no internal pull-up')
capacitor('C5', '100nF', 'C14663', EXPANDER_X + 132.08, EXPANDER_Y + 81.28, '+3V3', 'GND', note='at U5 VDD')


# --- Coil driver channels -------------------------------------------------------
def coil_channel(channel, ox, oy):
    """Low-side N-FET into a 12/24V contactor coil, flyback across the terminal, LED on the logic side."""
    fields = channel_fields(channel)
    block('COIL CH%d' % channel, ox, oy, ox + 68.58, oy + 60.96)
    y0 = oy + 12.7       # V_COIL rail
    y1 = y0 + 17.78      # switched-low coil node
    xd, xf, xj = ox + 20.32, ox + 40.64, ox + 55.88
    flyback = diode('D4%d' % channel, 'SS110', 'C2482', FP_SMA, xd, y0 + 3.81, WIRED, WIRED,
                    lib_id='Device:D_Schottky', note='coil flyback, 100V 1A', fields=fields)
    terminal = connector('J2%d' % channel, 'COIL%d' % channel, xj + 5.08, y0, WIRED, WIRED, FP_PLUGGABLE,
                         PLUGGABLE_LCSC, PLUGGABLE_NOTE + '; 1 = +V_COIL, 2 = switched low',
                         facing_right=False, fields=fields)
    fet = place('Transistor_FET:Q_NMOS_GSD', 'Q1%d' % channel, 'AO3422', xf - 2.54, y1 + 5.08,
                {'1': WIRED, '2': 'GND', '3': WIRED}, FP_SOT23, 'C37130',
                note='55V 2.1A, Vgs(th) <= 2V, Rds(on) <= 200 mOhm @ 2.5V (datasheets/AO3422.pdf)',
                reference_at=(5.08, -1.27), value_at=(5.08, 1.27), justify='left', fields=fields)
    pull_down = resistor('R6%d' % channel, '100k', 'C25803', ox + 26.67, y1 + 8.89, WIRED, 'GND',
                         note='gate pull-down', fields=fields)
    led_resistor = resistor('R5%d' % channel, '1k', 'C21190', ox + 15.24, y1 + 8.89, WIRED, WIRED,
                            note='LED ~1.4 mA from the 3.3V gate drive', fields=fields)
    led = place('Device:LED', 'D5%d' % channel, 'KT-0603R', ox + 15.24, y1 + 16.51, {'1': 'GND', '2': WIRED},
                FP_LED, 'C2286', note='coil commanded on', rotation=90, reference_at=(-2.54, -1.27),
                value_at=(-2.54, 1.27), justify='right', fields=fields)
    rail = [(ox + 7.62, y0), flyback['1'], terminal['1']]
    wire_path(*rail)
    junction(flyback['1'])
    wire_label('V_COIL', rail[0])
    wire_path(flyback['2'], (xd, y1))
    drain = [(xd, y1), fet['3'], (xf + 5.08, y1), (xj, y1), terminal['2']]
    wire_path(*drain)
    junction(fet['3'])
    wire_label('COIL_%d' % channel, (xf + 5.08, y1))
    gate = [(ox + 7.62, y1 + 5.08), led_resistor['1'], pull_down['1'], fet['1']]
    wire_path(*gate)
    junction(led_resistor['1'])
    junction(pull_down['1'])
    wire_label('COIL_DRIVE_%d' % channel, gate[0])


for channel in CHANNELS:
    column, row = (channel - 1) // 4, (channel - 1) % 4
    coil_channel(channel, 543.56 + column * 73.66, 132.08 + row * 66.04)

# --- Voltage sense (mains corner) ----------------------------------------------
MAINS_X, MAINS_Y = 15.24, 342.9
block('VOLTAGE SENSE (MAINS CORNER)', MAINS_X, MAINS_Y, MAINS_X + 177.8, MAINS_Y + 104.14)
block('MAINS ZONE', MAINS_X + 3.81, MAINS_Y + 7.62, MAINS_X + 53.34, MAINS_Y + 99.06)
note_text('\n'.join([
    'ZMPT101B 2 mA:2 mA, 1:1, rated burden 100R',
    'Primary: 4 x 30k 1206 = 120k',
    '  120 V -> 1.00 mA,  140 V -> 1.17 mA (< 2 mA rated)',
    '  per resistor @ 140 V: 35 V rms / 49 V pk (200 V rated),',
    '  41 mW (250 mW rated)',
    'Secondary burden 100R (= rated): 100 mV rms @ 120 V,',
    '  117 mV rms / 165 mV pk @ 140 V',
    '  ADE7953 V channel PGA 2 = +/-250 mV pk -> 66% @ 140 V',
    'Fans out to all 4 ADE7953 VP via 1k + 33nF each',
    '  (4 x 540k input load on 100R: 0.07%)',
    '',
    'LAYOUT: everything left of the barrier line is MAINS.',
    '  Routed slot under T1 between P and S pins,',
    '  >= 6.4 mm creepage mains to SELV, keep-out for',
    '  all SELV copper/parts, no ground pour in the zone.',
]), MAINS_X + 76.2, MAINS_Y + 12.7)
j3 = connector('J3', 'MAINS_SENSE', MAINS_X + 10.16, MAINS_Y + 25.4, 'MAINS_LINE', 'MAINS_NEUTRAL',
               FP_MAINS_TERMINAL, 'C7509570', 'Phoenix 1729128 MKDS 1,5/2-5,08, 400V; 1 = L, 2 = N')
chain_x = MAINS_X + 45.72
top = MAINS_Y + 12.7
fuse = place('Device:Fuse', 'F1', '100mA 250V', chain_x, top + 6.35, {'1': WIRED, '2': WIRED}, FP_FUSE,
             'C178781', note='Littelfuse 37001000000 (370 TR5, 250VAC, 35A break)')
wire_path((chain_x, top), fuse['1'])
wire_label('MAINS_LINE', (chain_x, top))
previous = fuse['2']
for index in range(4):
    drop = resistor('R10%d' % (index + 1), '30k', 'C17999', chain_x, top + 16.51 + index * 10.16, WIRED, WIRED,
                    footprint=FP_R1206, note='1206 200V 250mW; mains series string')
    node = (chain_x, previous[1] + 1.27)
    wire_path(previous, node, drop['1'])
    wire_label('MAINS_FUSED' if index == 0 else 'MAINS_DROP_%d' % index, node)
    previous = drop['2']
transformer = place('load_switch:ZMPT101B', 'T1', 'ZMPT101B', chain_x + 7.62, top + 58.42,
                    {'1': WIRED, '2': 'MAINS_NEUTRAL', '3': WIRED, '4': 'GND'},
                    'load_switch:ZMPT101B', 'C111858', note='4 kV isolation; slot between P and S pins',
                    reference_at=(0, -8.89), value_at=(0, 8.89), justify=None)
primary_node = (chain_x, previous[1] + 2.54)
wire_path(previous, primary_node, transformer['1'])
wire_label('MAINS_PRIMARY', primary_node)
burden_x = chain_x + 25.4
sense_burden = resistor('R105', '100', 'C22775', burden_x, transformer['3'][1] + 3.81, WIRED, 'GND',
                        note='ZMPT secondary burden (rated 100R)')
sense_out = (chain_x + 38.1, transformer['3'][1])
wire_path(transformer['3'], sense_burden['1'], sense_out)
junction(sense_burden['1'])
wire_label('VOLTAGE_SENSE', sense_out)

# --- Bramble supply: V_COIL -> 5 V buck onto J7 pin 2 -------------------------------
BUCK_X, BUCK_Y = 294.64, 408.94
block('BRAMBLE SUPPLY (5V BUCK -> J7 PIN 2)', BUCK_X, BUCK_Y, BUCK_X + 238.76, BUCK_Y + 68.58,
      ['LMR16006X datasheet Figure 9 (5 V 0.6 A, 0.7 MHz): 100k SHDN pull-up, 100nF boot, 22uH, 54.9k/10k, 10uF out',
       'VIN 4-60 V (65 V abs max) covers 12/24 V and the 45.4 V TVS clamp. BRAMBLE_5V = 0.765 x (1 + 54.9k/10k) = 4.96 V',
       'Fault clamp: 5.6 V zener (5.32-5.88 V) after the buck, 1 A fast fuse before it -> a shorted high-side',
       'blows F2 instead of reaching the MCP1700 (6 V max) on the main board',
       'BUILD: Bramble v4 must have JP2 closed and NO battery on PMU_SUPPLY'])
rail_y = BUCK_Y + 40.64        # BUCK_INPUT
out_y = rail_y + 5.08          # switch node / BRAMBLE_5V
fuse_in = place('Device:Fuse', 'F2', '1A fast', BUCK_X + 15.24, rail_y, {'1': 'V_COIL', '2': WIRED}, FP_FUSE_1206,
                'C151135', note='Littelfuse 0466001.NRHF, 63 V 1 A fast', rotation=90,
                reference_at=(0, -2.54), value_at=(0, 2.54), justify=None)
c_in = capacitor('C201', '4.7uF 50V', 'C29823', BUCK_X + 30.48, rail_y + 3.81, WIRED, 'GND', footprint=FP_C1206,
                 note='Cin, at U6 VIN')
r_enable = resistor('R201', '100k', 'C25803', BUCK_X + 43.18, rail_y + 3.81, WIRED, WIRED,
                    note='SHDN pull-up per Figure 9')
flag_buck = power_flag(WIRED, BUCK_X + 53.34, rail_y)
regulator = place('Regulator_Switching:LMR16006YQ', 'U6', 'LMR16006XDDCR', BUCK_X + 81.28, rail_y + 5.08,
                  {'5': WIRED, '4': WIRED, '2': 'GND', '1': WIRED, '6': WIRED, '3': 'BUCK_FEEDBACK'},
                  FP_TSOT23_6, 'C87080', note='0.6 A, 0.7 MHz (X version), VIN 4-60 V',
                  reference_at=(0, -10.16), value_at=(0, 12.7))
input_rail = [fuse_in['2'] if fuse_in['2'][0] > fuse_in['1'][0] else fuse_in['1'],
              c_in['1'], r_enable['1'], flag_buck['1'], regulator['5']]
wire_path(*input_rail)
for point in input_rail[1:4]:
    junction(point)
wire_label('BUCK_INPUT', (BUCK_X + 35.56, rail_y))
enable_x = BUCK_X + 58.42
wire_path(r_enable['2'], (enable_x, r_enable['2'][1]), (enable_x, regulator['4'][1]), regulator['4'])
wire_label('BUCK_ENABLE', (BUCK_X + 45.72, r_enable['2'][1]))
boot = capacitor('C202', '100nF', 'C14663', BUCK_X + 101.6, out_y - 3.81, WIRED, WIRED, note='Cboot')
wire_path(regulator['1'], (BUCK_X + 96.52, regulator['1'][1]), (BUCK_X + 96.52, boot['1'][1]), boot['1'])
wire_label('BUCK_BOOT', (BUCK_X + 96.52, boot['1'][1]))
catch = diode('D201', 'SS110', 'C2482', FP_SMA, BUCK_X + 111.76, out_y + 6.35, WIRED, 'GND',
              lib_id='Device:D_Schottky', note='catch diode')
inductor = place('Device:L', 'L201', '22uH', BUCK_X + 124.46, out_y, {'1': WIRED, '2': WIRED}, FP_INDUCTOR, 'C83454',
                 note='SWPA6045S220MT, 1.8 A Irms / 2.2 A Isat, 89 mOhm', rotation=90,
                 reference_at=(0, -3.81), value_at=(0, -6.35), justify=None)
inductor_left, inductor_right = sorted([inductor['1'], inductor['2']])
switch = [regulator['6'], boot['2'], (BUCK_X + 111.76, out_y), inductor_left]
wire_path(*switch)
wire_path((BUCK_X + 111.76, out_y), catch['1'])
junction(boot['2'])
junction((BUCK_X + 111.76, out_y))
wire_label('BUCK_SWITCH', (BUCK_X + 114.3, out_y))
r_top = resistor('R202', '54.9k', 'C23077', BUCK_X + 137.16, out_y + 3.81, WIRED, WIRED)
r_bottom = resistor('R203', '10k', 'C25804', BUCK_X + 137.16, out_y + 11.43, WIRED, 'GND')
wire_path(r_top['2'], r_bottom['1'])
feedback_node = (BUCK_X + 137.16, r_top['2'][1])
wire_path(feedback_node, (BUCK_X + 142.24, feedback_node[1]))
junction(feedback_node)
wire_label('BUCK_FEEDBACK', (BUCK_X + 142.24, feedback_node[1]))
c_out_1 = capacitor('C203', '10uF', 'C15850', BUCK_X + 152.4, out_y + 3.81, WIRED, 'GND', footprint=FP_C0805,
                    note='Cout per Figure 9')
c_out_2 = capacitor('C204', '10uF', 'C15850', BUCK_X + 165.1, out_y + 3.81, WIRED, 'GND', footprint=FP_C0805,
                    note='second Cout for DC-bias derating')
clamp = diode('D202', '1SMA5919BT3G', 'C20555', FP_SMA, BUCK_X + 177.8, out_y + 3.81, WIRED, 'GND',
              note='5.6 V 1.5 W zener clamp (< 6 V MCP1700 limit)')
output = [inductor_right, r_top['1'], c_out_1['1'], c_out_2['1'], clamp['1'], (BUCK_X + 203.2, out_y)]
wire_path(*output)
for point in output[1:5]:
    junction(point)
wire_label('BRAMBLE_5V', output[-1])

# --- Test points + mounting ---------------------------------------------------
block('TEST / MOUNTING', 198.12, 342.9, 289.56, 403.86)
for index, net in enumerate(['V_COIL', 'VOLTAGE_SENSE', 'SPI_SCK', 'SPI_MOSI', 'SPI_MISO', 'EXPANDER_CS',
                             'METER_IRQ', 'METER_ZX', 'EXPANDER_SPARE_1', 'EXPANDER_SPARE_2',
                             'EXPANDER_SPARE_3', 'BRAMBLE_5V', 'GND']):
    place('Connector:TestPoint', 'TP%d' % (index + 1), net, 203.2 + index * 6.35, 360.68, {'1': net}, FP_TP,
          reference_at=(0, -4.45), value_at=(0, -4.45), hide_value=True, vertical_labels=True, in_bom=False)
for index in range(4):
    place('Mechanical:MountingHole', 'H%d' % (index + 1), 'MountingHole', 210.82 + index * 10.16, 393.7, {},
          FP_HOLE, reference_at=(0, -3.81), value_at=(0, 3.81), hide_value=True, in_bom=False)

# --- Build notes ----------------------------------------------------------------
block('BUILD / POPULATE', 294.64, 342.9, 533.4, 403.86, [
    'One board, 2-8 outlets. Parts carry Channel=<n> (or <a-b> for a meter IC) and Populate=always/optional.',
    '2-outlet build: U1 + its parts, CH1-2 front ends, CH1-2 coil drivers, U5, mains corner, power. Rest optional.',
    'Unfitted meter: its CS pull-up (R9k) stays fitted so the line idles high; its IRQ diode is unfitted',
    'so METER_IRQ is not loaded; an unfitted chip puts nothing on SPI_MISO (R4 holds it idle).',
    'Unfitted coil channel: the expander output stays unused (no FET, LED or pull-down).',
    '',
    'Sizing is for 8 channels at the strongest coil: V_COIL 8 x 0.5 A = 4 A (Q1 7 A),',
    'coil FETs 55 V vs 45.4 V TVS clamp, flyback 100 V 1 A.',
    'Mains-side nets: MAINS_* only (J3, F1, R101-R104, T1 primary). Everything else is SELV.',
    'Bramble v4 is powered from J7 pin 2 (5 V): close JP2 and fit NO battery on PMU_SUPPLY.',
])

# ---------------------------------------------------------------------------
# Write file
# ---------------------------------------------------------------------------
out = ['(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(generator_version "9.0")\n',
       '\t(uuid "%s")\n\t(paper "A1")\n' % ROOT_UUID,
       '\t(title_block (title "Bramble AC Load Switch I/O Board") (rev "A") (comment 1 "First-pass draft"))\n',
       '\t(lib_symbols\n']
for block_text, _ in lib_cache.values():
    out.append('\t\t' + block_text.replace('\n', '\n\t') + '\n')
out.append('\t)\n')
out.extend(items)
out.append('\t(sheet_instances (path "/" (page "1")))\n\t(embedded_fonts no)\n)\n')
open(PROJECT_DIR + PROJECT + '.kicad_sch', 'w').write(''.join(out))
print('wrote', PROJECT_DIR + PROJECT + '.kicad_sch')
