#!/usr/bin/env python3
"""Generate the duck door motor board PCB (placement, outline, holes, pours).

Run with KiCad's bundled Python (it provides the pcbnew module):
  /Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3 \
      gen_duck_door_pcb.py <netlist.net>

Zones are left unfilled: press B in KiCad (ZONE_FILLER needs the GUI app).

The netlist comes from `kicad-cli sch export netlist --format kicadsexpr`.
Footprints are linked to schematic symbols by UUID, so KiCad's
"Update PCB from Schematic" keeps working afterwards.
"""
import os
import re
import sys

import pcbnew

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
BOARD_PATH = os.path.join(PROJECT_DIR, 'bramble_duck_door.kicad_pcb')
FOOTPRINT_DIR = '/Applications/KiCad/KiCad.app/Contents/SharedSupport/footprints/'

# Board origin on the page, and outline: main board width, half its height.
ORIGIN_X = 100.0
ORIGIN_Y = 100.0
BOARD_WIDTH = 72.15
BOARD_HEIGHT = 35.33
# Top pair matches the Bramble main board holes (61.6 mm pitch); bottom pair mirrors it.
HOLE_POSITIONS = {'H1': (5.28, 5.95), 'H2': (66.88, 5.95), 'H3': (5.28, 29.38), 'H4': (66.88, 29.38)}

# Placement: reference -> (x, y, rotation degrees CCW), board-relative mm.
# Islands: connectors along the top edge; H-bridge under J3, power under J2,
# limit inputs under J4/J5, ribbon J1 top-right.
PLACEMENT = {
    # Connectors (top edge). Terminals rotated 180 so wire entry faces the edge:
    # pin 1 is then the RIGHT pin.
    'J3': (17.3, 5.4, 180),   # motor: pin 2 (MOTOR_B) left, pin 1 (MOTOR_A) right
    'J2': (29.5, 5.4, 180),   # 12V in: pin 2 (GND) left, pin 1 (VIN) right
    'J4': (36.6, 4.2, 0),     # limit open
    'J5': (45.6, 4.2, 0),     # limit closed
    'J1': (56.4, 6.0, 0),     # ribbon to main board J7
    # H-bridge island
    'U1': (14.5, 19.0, 90),   # top row: OUT2 GND OUT1 VM / bottom: IPROPI IN2 IN1 VREF
    'C3': (18.3, 17.2, 270),  # VM 100nF at pin 5
    'C2': (20.6, 19.5, 270),  # VM 10uF
    'R2': (9.0, 24.0, 180),   # R_IPROPI
    'C4': (9.0, 22.2, 180),
    'R3': (19.5, 24.0, 180),  # VREF divider
    'R4': (19.5, 25.8, 0),
    'C5': (19.5, 27.6, 0),
    # Power input island
    'Q1': (27.0, 13.8, 0),    # D right (under J2.1), S left (VM), G top-left
    'D2': (23.4, 13.6, 90),   # K bottom (VM), A top (GATE)
    'R1': (21.0, 12.7, 270),  # GATE top, GND bottom
    'D1': (27.0, 18.4, 0),    # TVS on VM
    'C1': (27.0, 25.5, 270),  # bulk, + on top
    # Supply sense island
    'R5': (32.0, 22.0, 270),
    'R6': (32.0, 25.0, 270),
    'C6': (34.0, 25.0, 270),
    # Limit switch islands
    'D3': (36.6, 10.0, 270),
    'R7': (34.6, 10.0, 90),
    'R8': (39.2, 9.0, 0),
    'C7': (41.6, 11.4, 270),
    'D4': (45.6, 10.0, 270),
    'R9': (43.6, 10.0, 90),
    'R10': (48.2, 9.0, 0),
    'C8': (50.6, 11.4, 270),
    # Decoupling + test points
    'C9': (50.8, 18.0, 0),
    'TP1': (32.2, 17.0, 0),   # VM
    'TP5': (32.2, 13.8, 0),   # GND
    'TP2': (5.6, 22.0, 0),    # I_SENSE
    'TP3': (17.3, 12.9, 0),   # MOTOR_A, in the OUT1 -> J3.1 path
    'TP4': (12.3, 12.9, 0),   # MOTOR_B, in the OUT2 -> J3.2 path
}

SILKSCREEN = [
    # (text, x, y, size, bottom). Pin labels go on the back, under each connector,
    # where there is room; the front carries a one-line legend.
    ('MOTOR', 14.8, 10.0, 1.0, True),
    ('GND   +12V', 27.0, 10.0, 1.0, True),
    ('OPEN', 37.9, 8.6, 1.0, True),
    ('CLOSED', 46.9, 8.6, 1.0, True),
    ('TO MAIN J7', 57.7, 25.6, 1.0, False),
    ('MOTOR | GND +12V | OPEN | CLOSED', 30.0, 31.6, 1.0, False),
    ('BRAMBLE DUCK DOOR  rev A', 45.0, 33.6, 1.0, False),
]


def mm(value):
    return pcbnew.FromMM(value)


def point(x, y):
    return pcbnew.VECTOR2I(mm(ORIGIN_X + x), mm(ORIGIN_Y + y))


def parse_netlist(path):
    text = open(path).read()
    components = {}
    # Match the symbol's own UUID, not the (sheetpath ... (tstamps "/")) before it.
    for match in re.finditer(r'\(comp \(ref "([^"]+)"\)(.*?)\(tstamps "([0-9a-f-]{36})"\)', text, re.S):
        reference, body, tstamp = match.groups()
        value = re.search(r'\(value "([^"]*)"\)', body).group(1)
        footprint = re.search(r'\(footprint "([^"]*)"\)', body).group(1)
        components[reference] = {'value': value, 'footprint': footprint, 'uuid': tstamp,
                                 'dnp': '(property (name "dnp"))' in body}
    nets = {}
    for match in re.finditer(r'\(net \(code "?\d+"?\) \(name "([^"]+)"\)(.*?)\)\s*(?=\(net \(code|\)\s*\)\s*$)',
                             text, re.S):
        name = match.group(1)  # keep the sheet prefix, e.g. '/VM'
        for reference, pin in re.findall(r'\(ref "([^"]+)"\) \(pin "([^"]+)"\)', match.group(2)):
            nets[(reference, pin)] = name
    return components, nets


def add_outline(board):
    shape = pcbnew.PCB_SHAPE(board)
    shape.SetShape(pcbnew.SHAPE_T_RECT)
    shape.SetStart(point(0, 0))
    shape.SetEnd(point(BOARD_WIDTH, BOARD_HEIGHT))
    shape.SetLayer(pcbnew.Edge_Cuts)
    shape.SetWidth(mm(0.1))
    board.Add(shape)


def add_ground_pour(board, layer, ground_net):
    zone = pcbnew.ZONE(board)
    zone.SetLayer(layer)
    zone.SetNet(ground_net)
    outline = zone.Outline()
    outline.NewOutline()
    for x, y in ((0, 0), (BOARD_WIDTH, 0), (BOARD_WIDTH, BOARD_HEIGHT), (0, BOARD_HEIGHT)):
        outline.Append(mm(ORIGIN_X + x), mm(ORIGIN_Y + y))
    zone.SetLocalClearance(mm(0.3))
    zone.SetMinThickness(mm(0.25))
    zone.SetThermalReliefGap(mm(0.4))
    zone.SetThermalReliefSpokeWidth(mm(0.5))
    zone.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    zone.SetZoneName('GND_' + pcbnew.LayerName(layer).replace('.', ''))
    board.Add(zone)


def add_text(board, text, x, y, size, bottom):
    item = pcbnew.PCB_TEXT(board)
    item.SetText(text)
    item.SetPosition(point(x, y))
    item.SetLayer(pcbnew.B_SilkS if bottom else pcbnew.F_SilkS)
    item.SetMirrored(bottom)
    item.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
    item.SetTextThickness(mm(size * 0.15))
    board.Add(item)


def main():
    components, pin_nets = parse_netlist(sys.argv[1])
    board = pcbnew.CreateEmptyBoard()
    board.SetCopperLayerCount(2)

    net_items = {}
    for name in sorted(set(pin_nets.values())):
        item = pcbnew.NETINFO_ITEM(board, name)
        board.Add(item)
        net_items[name] = item

    for reference, component in sorted(components.items()):
        library, name = component['footprint'].split(':')
        footprint = pcbnew.FootprintLoad(os.path.join(FOOTPRINT_DIR, library + '.pretty'), name)
        if footprint is None:
            sys.exit('missing footprint %s' % component['footprint'])
        footprint.SetFPID(pcbnew.LIB_ID(library, name))
        footprint.SetReference(reference)
        footprint.SetValue(component['value'])
        footprint.SetPath(pcbnew.KIID_PATH('/' + component['uuid']))
        footprint.SetDNP(component['dnp'])
        # Reference designators live on the fab layer (assembly drawing); the
        # silkscreen carries functional labels instead.
        footprint.Reference().SetLayer(pcbnew.F_Fab)
        if reference in HOLE_POSITIONS:
            x, y = HOLE_POSITIONS[reference]
            rotation = 0
        elif reference in PLACEMENT:
            x, y, rotation = PLACEMENT[reference]
        else:
            sys.exit('no placement for %s' % reference)
        footprint.SetPosition(point(x, y))
        footprint.SetOrientationDegrees(rotation)
        for pad in footprint.Pads():
            net = pin_nets.get((reference, pad.GetNumber()))
            if net:
                pad.SetNet(net_items[net])
        board.Add(footprint)

    add_outline(board)
    for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
        add_ground_pour(board, layer, net_items['GND'])
    for text, x, y, size, bottom in SILKSCREEN:
        add_text(board, text, x, y, size, bottom)

    # Zones are left unfilled (press B in KiCad): ZONE_FILLER needs the GUI
    # app, which is not available from a standalone script.
    board.Save(BOARD_PATH)
    print('wrote', BOARD_PATH)


if __name__ == '__main__':
    main()
