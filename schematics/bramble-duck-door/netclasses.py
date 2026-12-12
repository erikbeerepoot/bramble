#!/usr/bin/env python3
"""Net classes for the duck door board: the single source of truth.

Writes the classes, net patterns and predefined track/via sizes into
bramble_duck_door.kicad_pro. Run it with KiCad closed (KiCad rewrites the
project file on save), and after any script that calls pcbnew's board.Save():
a standalone pcbnew save resets the project's net classes to defaults.

  python3 netclasses.py

dsn_classes.py imports CLASSES so the autorouter uses the same widths.
"""
import json
import os

PROJECT_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'bramble_duck_door.kicad_pro')

# name: (track width, clearance, via diameter, via drill, net patterns), mm.
# Sizing: for the strongest drop-in driver, not the duck motor. DRV8251A peaks at
# 4.1 A (DRV8231A 3.7 A), and its overcurrent trip sits at about that level, so
# design for 4.5 A. IPC-2221, 1 oz outer copper, 10 C rise: 4.5 A needs ~2.4 mm.
# Neck down to ~0.6 mm only for the short stubs into U1's 1.27 mm-pitch pins.
CLASSES = {
    'Default': (0.25, 0.2, 0.6, 0.3, []),
    '12V': (2.5, 0.3, 1.0, 0.5, ['/VIN', '/VM']),
    'Motor': (2.5, 0.3, 1.0, 0.5, ['/MOTOR_A', '/MOTOR_B']),
    'GND': (2.0, 0.2, 0.8, 0.4, ['GND']),
    '3V3': (0.5, 0.2, 0.6, 0.3, ['+3V3']),
}

# Offered in the track-width / via-size dropdowns (W / V cycle through them),
# for necking down at fine-pitch pads.
TRACK_WIDTHS = [0.25, 0.4, 0.6, 1.0, 1.5, 2.0, 2.5]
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
