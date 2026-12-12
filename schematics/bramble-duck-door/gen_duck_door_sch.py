#!/usr/bin/env python3
"""Generate the first-pass duck door motor board schematic (KiCad 9).

Functional blocks are wired together; net labels only where a signal leaves its block.
Unwired pins get a short stub ending in a label or power symbol.
"""
import math
import re
import sys
import uuid

KICAD_SYM = '/Applications/KiCad/KiCad.app/Contents/SharedSupport/symbols/'
PROJECT_DIR = '/Users/erikbeerepoot/Code/bramble/schematics/bramble-duck-door/'
PROJECT = 'bramble_duck_door'
ROOT_UUID = str(uuid.uuid4())
GRID = 1.27
WIRED = ''  # pin is wired by hand in the circuit section
STUB_HORIZONTAL = 5.08
STUB_VERTICAL = 2.54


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
    'Connector_Generic': KICAD_SYM + 'Connector_Generic.kicad_sym',
    'Connector': KICAD_SYM + 'Connector.kicad_sym',
    'Mechanical': KICAD_SYM + 'Mechanical.kicad_sym',
    'power': KICAD_SYM + 'power.kicad_sym',
    'duck_door': PROJECT_DIR + 'duck_door.kicad_sym',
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
    # GND hangs down, supplies point up — unless the stub goes the other way.
    if points_down:
        rotation = 180 if direction == 90 else 0
    else:
        rotation = 180 if direction == 270 else 0
    counters['#PWR'] += 1
    reference = '#PWR%02d' % counters['#PWR']
    value = lib_id.split(':')[1]
    text_y = y + 3.81 if (points_down != (rotation == 180)) else y - 3.81
    text = ('\t(symbol (lib_id "%s") (at %s %s %d) (unit 1) (exclude_from_sim no) (in_bom yes) (on_board yes) (dnp no) (uuid "%s")\n'
            % (lib_id, fmt(x), fmt(y), rotation, new_uuid()))
    text += prop('Reference', reference, x, y, hide=True)
    text += prop('Value', value, x, text_y)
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
          justify=None, hide_value=False, hide_reference=False, vertical_labels=False, in_bom=True):
    """Place a symbol; each pin gets a wire stub ending in a label/power symbol."""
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
FP_C0603 = 'Capacitor_SMD:C_0603_1608Metric'
FP_C1206 = 'Capacitor_SMD:C_1206_3216Metric'
FP_CP = 'Capacitor_SMD:CP_Elec_6.3x7.7'
FP_SMB = 'Diode_SMD:D_SMB'
FP_SOD123 = 'Diode_SMD:D_SOD-123'
FP_SOD323 = 'Diode_SMD:D_SOD-323'
FP_SOT23 = 'Package_TO_SOT_SMD:SOT-23'
FP_DRIVER = 'Package_SO:Texas_HTSOP-8-1EP_3.9x4.9mm_P1.27mm_EP2.95x4.9mm_Mask2.4x3.1mm_ThermalVias'
FP_IDC = 'Connector_IDC:IDC-Header_2x06_P2.54mm_Vertical'
FP_TERMINAL = 'TerminalBlock_Phoenix:TerminalBlock_Phoenix_MKDS-1,5-2_1x02_P5.00mm_Horizontal'
FP_XH2 = 'Connector_JST:JST_XH_B2B-XH-A_1x02_P2.50mm_Vertical'
FP_TP = 'TestPoint:TestPoint_Pad_D1.5mm'
FP_HOLE = 'MountingHole:MountingHole_3.5mm_Pad'  # matches Bramble main board

CONNECTOR_FIELDS = {'reference_at': (0, -3.81), 'value_at': (0, 6.35)}


def resistor(reference, value, lcsc, x, y, top, bottom, horizontal=False, **kwargs):
    if horizontal and 'reference_at' not in kwargs:
        kwargs.update(reference_at=(-2.54, -2.54), value_at=(2.54, -2.54))
    if horizontal:
        # Rotated 90: pin 1 left, pin 2 right.
        return place('Device:R_US', reference, value, x, y, {'1': top, '2': bottom}, FP_R0603, lcsc,
                     rotation=90, **kwargs)
    return place('Device:R_US', reference, value, x, y, {'1': top, '2': bottom}, FP_R0603, lcsc, **kwargs)


def capacitor(reference, value, lcsc, x, y, top, bottom, footprint=FP_C0603, **kwargs):
    return place('Device:C', reference, value, x, y, {'1': top, '2': bottom}, footprint, lcsc, **kwargs)


def diode(reference, value, lcsc, footprint, x, y, cathode, anode, note=''):
    # Rotated 270: cathode up, anode down.
    return place('Device:D_Zener', reference, value, x, y, {'1': cathode, '2': anode}, footprint, lcsc,
          note=note, rotation=270, reference_at=(2.54, -1.27), value_at=(2.54, 1.27), justify='left')


def connector(reference, value, x, y, pin1, pin2, footprint, lcsc, note, facing_right=True, flip=False):
    # Connectors facing left sit above other wiring; keep their fields on top.
    fields = CONNECTOR_FIELDS if facing_right else {'reference_at': (0, -6.35), 'value_at': (0, -3.81)}
    return place('Connector_Generic:Conn_01x02', reference, value, x, y, {'1': pin1, '2': pin2},
                 footprint, lcsc, note=note, mirror=facing_right, flip=flip, **fields)


# ---------------------------------------------------------------------------
# Circuit
# ---------------------------------------------------------------------------
# --- 12V input + protection -------------------------------------------------
block('12V INPUT & PROTECTION', 15.24, 20.32, 134.62, 80.01)
RAIL_Y = 43.18
j2 = connector('J2', '12V_IN', 25.4, RAIL_Y, WIRED, WIRED, FP_TERMINAL, 'C474881', 'KF301-5.0-2P')
j2_ground = (38.1, 45.72)
wire_path(j2['2'], j2_ground, (38.1, 50.8))
power_symbol('power:GND', 38.1, 50.8, 270)
power_flag(WIRED, j2_ground[0], j2_ground[1], rotation=270)
# Rotated 90: drain left, source right, gate down.
q1 = place('Transistor_FET:TP0610T', 'Q1', 'HL3407A', 50.8, 45.72,
           {'1': WIRED, '2': WIRED, '3': WIRED}, FP_SOT23, 'C28646269',
           note='30V 4.1A Vgs +/-20V, 1=G 2=S 3=D (datasheets/hl3407a.pdf)', rotation=90,
           reference_at=(0, -8.89), value_at=(0, -6.35))
d2 = diode('D2', 'BZT52C12', 'C19077410', FP_SOD123, 63.5, 50.8, WIRED, WIRED, note='Vgs clamp')
r1 = resistor('R1', '100k', 'C25803', 73.66, 62.23, WIRED, 'GND')
wire_path(j2['1'], (38.1, RAIL_Y), q1['3'])
wire_label('VIN', (38.1, RAIL_Y))
gate_node = (63.5, 58.42)
wire_path(q1['1'], (50.8, 58.42), gate_node, r1['1'])
wire_path(d2['2'], gate_node)
junction(gate_node)
wire_label('GATE', (53.34, 58.42))

# Bulk + TVS on the protected 12V rail, set apart from the FET.
note_text('BULK / TVS', 91.44, 33.02)
d1 = diode('D1', 'SMBJ15A', 'C19077569', FP_SMB, 93.98, 46.99, WIRED, 'GND', note='15V standoff, unidirectional')
c1 = place('Device:C_Polarized', 'C1', '100uF 35V', 109.22, 46.99, {'1': WIRED, '2': 'GND'}, FP_CP, 'C2836442')
flag_vm = power_flag(WIRED, 119.38, RAIL_Y)
rail = [q1['2'], (63.5, RAIL_Y), d1['1'], c1['1'], flag_vm['1'], (127, RAIL_Y)]
wire_path(*rail)
for point in rail[1:-1]:
    junction(point)
wire_path(d2['1'], (63.5, RAIL_Y))
wire_label('VM', rail[-1])

# --- Decoupling -------------------------------------------------------------
block('DECOUPLING', 139.7, 20.32, 205.74, 80.01,
      ['VM: at U1 pin 5.   +3V3: at J1 pin 1.'])
vm_start = (144.78, RAIL_Y)
c2 = capacitor('C2', '10uF 50V', 'C13585', 152.4, 46.99, WIRED, 'GND', footprint=FP_C1206)
c3 = capacitor('C3', '100nF 50V', 'C14663', 167.64, 46.99, WIRED, 'GND')
wire_path(vm_start, c2['1'], c3['1'])
junction(c2['1'])
wire_label('VM', vm_start, 180)
supply_start = (180.34, RAIL_Y)
power_symbol('power:+3V3', supply_start[0], supply_start[1], 90)
c9 = capacitor('C9', '100nF', 'C14663', 187.96, 46.99, WIRED, 'GND')
flag_3v3 = power_flag(WIRED, 198.12, RAIL_Y)
wire_path(supply_start, c9['1'], flag_3v3['1'])
junction(c9['1'])

# --- H-bridge ---------------------------------------------------------------
block('H-BRIDGE', 15.24, 85.09, 134.62, 147.32,
      ['DRV8251A (alt DRV8231A, same pinout)',
       'VREF = 3.3V x 27k / (10k + 27k) = 2.41 V',
       'I_TRIP = VREF / (R2 x 1575 uA/A) = 1.53 A',
       'I_SENSE = 1.575 V/A'])
u1 = place('duck_door:DRV8251ADDA', 'U1', 'DRV8251ADDA', 73.66, 124.46,
           {'3': 'IN1', '2': 'IN2', '4': WIRED, '5': 'VM', '7': 'GND', '9': 'GND',
            '6': WIRED, '8': WIRED, '1': WIRED},
           FP_DRIVER, 'C5218844', note='thermal vias tented/plugged; wide VM/OUT/GND',
           reference_at=(-7.62, -11.43), value_at=(3.81, 11.43), justify='left')
r3 = resistor('R3', '10k', 'C25804', 25.4, 120.65, '+3V3', WIRED)
r4 = resistor('R4', '27k', 'C22967', 25.4, 133.35, WIRED, 'GND')
c5 = capacitor('C5', '100nF', 'C14663', 35.56, 130.81, WIRED, 'GND')
vref_node = (25.4, 127)
wire_path(r3['2'], vref_node, r4['1'])
wire_path(vref_node, c5['1'], (48.26, 127), u1['4'])
junction(vref_node)
junction(c5['1'])
wire_label('VREF', (48.26, 127))

j3 = connector('J3', 'MOTOR', 109.22, 119.38, WIRED, WIRED, FP_TERMINAL, 'C474881', 'KF301-5.0-2P',
               facing_right=False)
wire_path(u1['6'], (86.36, 119.38), j3['1'])
wire_label('MOTOR_A', (86.36, 119.38))
wire_path(u1['8'], (91.44, 121.92), j3['2'])
wire_label('MOTOR_B', (91.44, 121.92))

r2 = resistor('R2', '1k', 'C21190', 91.44, 130.81, WIRED, 'GND', note='R_IPROPI')
c4 = capacitor('C4', '10nF', 'C57112', 101.6, 130.81, WIRED, 'GND', dnp=True)
wire_path(u1['1'], r2['1'], c4['1'], (111.76, 127))
junction(r2['1'])
junction(c4['1'])
wire_label('I_SENSE', (111.76, 127))

# --- Ribbon to main board -----------------------------------------------------
block('MAIN BOARD RIBBON (J7)', 139.7, 85.09, 205.74, 147.32,
      ['+9V and VDD not connected'])
place('Connector_Generic:Conn_02x06_Odd_Even', 'J1', 'J7_RIBBON', 170.18, 121.92,
      {'1': '+3V3', '2': None, '3': None, '4': 'VM_SENSE', '5': None, '6': 'I_SENSE',
       '7': 'LIMIT_CLOSED', '8': 'IN2', '9': 'LIMIT_OPEN', '10': 'IN1', '11': None, '12': 'GND'},
      FP_IDC, 'C9136', note='VERIFY C9136 is 2x6', reference_at=(1.27, -8.89), value_at=(1.27, 11.43))

# --- Limit switches -----------------------------------------------------------
block('LIMIT SWITCH INPUTS', 15.24, 152.4, 134.62, 231.14,
      ['Active low.  RC = 1k x 100nF = 100 us'])


def limit_input(name, line_y, connector_reference, pullup, tvs, series, cap):
    connector_pins = connector(connector_reference, name, 25.4, line_y, WIRED, 'GND',
                               FP_XH2, 'C158012', 'JST B2B-XH-A')
    pullup_pins = resistor(pullup, '100k', 'C25803', 38.1, line_y - 3.81, '+3V3', WIRED)
    tvs_pins = diode(tvs, 'H3V3HD3U', 'C20615801', FP_SOD323, 48.26, line_y + 3.81, WIRED, 'GND',
                     note='ESD, 3.3V')
    series_pins = resistor(series, '1k', 'C21190', 81.28, line_y, WIRED, WIRED, horizontal=True)
    cap_pins = capacitor(cap, '100nF', 'C14663', 96.52, line_y + 3.81, WIRED, 'GND')
    switch_label = (53.34, line_y)
    wire_path(connector_pins['1'], pullup_pins['2'], tvs_pins['1'], switch_label, series_pins['1'])
    junction(pullup_pins['2'])
    junction(tvs_pins['1'])
    wire_label(name + '_SW', switch_label)
    output = (106.68, line_y)
    wire_path(series_pins['2'], cap_pins['1'], output)
    junction(cap_pins['1'])
    wire_label(name, output)


limit_input('LIMIT_OPEN', 176.53, 'J4', 'R7', 'D3', 'R8', 'C7')
limit_input('LIMIT_CLOSED', 207.01, 'J5', 'R9', 'D4', 'R10', 'C8')

# --- Supply sense -------------------------------------------------------------
block('SUPPLY SENSE', 139.7, 152.4, 205.74, 231.14,
      ['VM_SENSE = VM x 220k / 1.22M', '2.16 V @ 12 V,  3.3 V @ 18.3 V'])
r5 = resistor('R5', '1M', 'C22935', 154.94, 176.53, 'VM', WIRED)
r6 = resistor('R6', '220k', 'C22961', 154.94, 189.23, WIRED, 'GND')
c6 = capacitor('C6', '100nF', 'C14663', 165.1, 186.69, WIRED, 'GND')
sense_node = (154.94, 182.88)
wire_path(r5['2'], sense_node, r6['1'])
wire_path(sense_node, c6['1'], (177.8, 182.88))
junction(sense_node)
junction(c6['1'])
wire_label('VM_SENSE', (177.8, 182.88))

# --- Test points + mounting ---------------------------------------------------
block('TEST / MOUNTING', 210.82, 20.32, 256.54, 80.01)
for index, net in enumerate(['VM', 'I_SENSE', 'MOTOR_A', 'MOTOR_B', 'GND']):
    place('Connector:TestPoint', 'TP%d' % (index + 1), net, 215.9 + index * 5.08, 38.1, {'1': net}, FP_TP,
          reference_at=(0, -4.45), value_at=(0, -4.45), hide_value=True, vertical_labels=True, in_bom=False)
for index in range(4):
    place('Mechanical:MountingHole', 'H%d' % (index + 1), 'MountingHole', 218.44 + index * 7.62, 68.58, {},
          FP_HOLE, reference_at=(0, -3.81), value_at=(0, 3.81), hide_value=True, in_bom=False)

# ---------------------------------------------------------------------------
# Write file
# ---------------------------------------------------------------------------
out = ['(kicad_sch\n\t(version 20250114)\n\t(generator "eeschema")\n\t(generator_version "9.0")\n',
       '\t(uuid "%s")\n\t(paper "A3")\n' % ROOT_UUID,
       '\t(title_block (title "Bramble Duck Door Motor Board") (rev "A") (comment 1 "First-pass draft"))\n',
       '\t(lib_symbols\n']
for block, _ in lib_cache.values():
    out.append('\t\t' + block.replace('\n', '\n\t') + '\n')
out.append('\t)\n')
out.extend(items)
out.append('\t(sheet_instances (path "/" (page "1")))\n\t(embedded_fonts no)\n)\n')
open(PROJECT_DIR + PROJECT + '.kicad_sch', 'w').write(''.join(out))
print('wrote', PROJECT_DIR + PROJECT + '.kicad_sch')
