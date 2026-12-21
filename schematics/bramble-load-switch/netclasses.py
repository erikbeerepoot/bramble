#!/usr/bin/env python3
"""Net classes for the AC load switch I/O board: the single source of truth.

Writes the classes, net patterns and predefined track/via sizes into
bramble_load_switch.kicad_pro. Run it with KiCad closed (KiCad rewrites the
project file on save), and after any script that calls pcbnew's board.Save():
a standalone pcbnew save resets the project's net classes to defaults.

  python3 netclasses.py

Same layout as bramble-duck-door/netclasses.py; add a dsn_classes.py like the
duck door's when the board gets autorouted.
"""
import json
import os

PROJECT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bramble_load_switch.kicad_pro')

# name: (track width, clearance, via diameter, via drill, net patterns), mm.
# Sizing: for the strongest build, all 8 channels populated with the biggest
# likely coil (40A contactors: 5-10 W, 0.5 A per coil at 12 V). V_COIL: 8 x 0.5 A
# = 4 A. IPC-2221, 1 oz outer copper, 10 C rise: 4 A needs ~2.0 mm -> 2.5 mm.
# Each coil carries 0.5 A -> 0.6 mm.
# Bramble 5 V buck: <= 0.6 A out, ~0.3 A in -> 0.6 mm; keep the switch loop short.
# Mains: ~1 mA, so width is mechanical; clearance is the point. 2.5 mm between
# MAINS_* nets (functional, 120 V); mains-to-SELV creepage (>= 6.4 mm plus the
# slot under T1) is a keep-out drawn in layout, not a net-class rule.
CLASSES = {
    'Default': (0.25, 0.2, 0.6, 0.3, []),
    'V_COIL': (2.5, 0.3, 1.0, 0.5, ['/VIN', '/V_COIL']),
    'Coil': (0.6, 0.3, 0.8, 0.4, ['/COIL_?']),
    'Buck': (0.6, 0.2, 0.8, 0.4, ['/BUCK_INPUT', '/BUCK_SWITCH', '/BRAMBLE_5V']),
    'Mains': (0.5, 2.5, 0.8, 0.4, ['/MAINS_*']),
    'GND': (1.0, 0.2, 0.8, 0.4, ['GND']),
    '3V3': (0.5, 0.2, 0.6, 0.3, ['+3V3']),
}

# Offered in the track-width / via-size dropdowns (W / V cycle through them).
TRACK_WIDTHS = [0.25, 0.4, 0.6, 1.0, 1.5, 2.5]
VIA_SIZES = [(0.6, 0.3), (0.8, 0.4), (1.0, 0.5)]


def apply(path=PROJECT_PATH):
    project = json.load(open(path))
    settings = project['net_settings']
    template = next(c for c in settings['classes'] if c['name'] == 'Default')
    classes = []
    for priority, (name, (width, clearance, via_diameter, via_drill, _)) in enumerate(CLASSES.items()):
        entry = dict(template)
        entry.update(name=name, track_width=width, clearance=clearance,
                     via_diameter=via_diameter, via_drill=via_drill,
                     priority=2147483647 if name == 'Default' else priority)
        classes.append(entry)
    settings['classes'] = classes
    settings['netclass_patterns'] = [{'netclass': name, 'pattern': pattern}
                                     for name, (*_, patterns) in CLASSES.items() for pattern in patterns]
    settings['netclass_assignments'] = None

    design = project['board']['design_settings']
    # KiCad keeps a leading 0 entry meaning "use net class".
    design['track_widths'] = [0.0] + TRACK_WIDTHS
    design['via_dimensions'] = [{'diameter': 0.0, 'drill': 0.0}] + [
        {'diameter': d, 'drill': h} for d, h in VIA_SIZES]
    with open(path, 'w') as handle:
        json.dump(project, handle, indent=2)
        handle.write('\n')


if __name__ == '__main__':
    apply()
    for name, (width, clearance, via_diameter, via_drill, patterns) in CLASSES.items():
        print('%-8s %4.2f mm track, %4.2f clearance, via %.1f/%.1f  %s'
              % (name, width, clearance, via_diameter, via_drill, ' '.join(patterns)))
