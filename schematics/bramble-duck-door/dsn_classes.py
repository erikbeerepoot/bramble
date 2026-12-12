"""Add the netclasses.py classes (and a power via) to a KiCad-exported Specctra DSN."""
import re
import sys

from netclasses import CLASSES

path = sys.argv[1]
text = open(path).read()
small_via = '"Via[0-1]_600:300_um"'
power_via = '"Via[0-1]_800:400_um"'
power_classes = {name: spec for name, spec in CLASSES.items() if name != 'Default'}
power_nets = [net for *_, patterns in power_classes.values() for net in patterns]

# Power via padstack + allow both vias.
text = text.replace('    (padstack %s\n' % small_via,
                    '    (padstack %s\n      (shape (circle F.Cu 800))\n      (shape (circle B.Cu 800))\n'
                    '      (attach off)\n    )\n    (padstack %s\n' % (power_via, small_via), 1)
text = text.replace('    (via %s)\n' % small_via, '    (via %s %s)\n' % (small_via, power_via), 1)

# Rebuild the class section.
start = text.index('    (class kicad_default')
end = text.index('  (wiring')
default_block = text[start:end]
names = re.findall(r'"[^"]+"|[^\s()]+', default_block.split('(circuit')[0])[2:]
signal_nets = [n for n in names if n not in power_nets and n != 'GND']


def net_class(name, nets, width, clearance, via):
    return ('    (class %s %s\n      (circuit\n        (use_via %s)\n      )\n'
            '      (rule\n        (width %d)\n        (clearance %d)\n      )\n    )\n'
            % (name, ' '.join(nets), via, width, clearance))


# Route with more clearance than KiCad's 0.2 mm rule: Freerouting occasionally
# squeezes a track below its own clearance, and the margin absorbs that.
classes = net_class('kicad_default', signal_nets, 250, 250, small_via)
for name, (width, clearance, _, _, nets) in power_classes.items():
    classes += net_class('"%s"' % name, nets, round(width * 1000), round(max(clearance, 0.25) * 1000), power_via)
text = text.replace('      (clearance 200)\n      (clearance 50 (type smd_smd))',
                    '      (clearance 250)\n      (clearance 50 (type smd_smd))', 1)
text = text[:start] + classes + '  )\n' + text[end:]
open(path, 'w').write(text)
print('signal nets:', len(signal_nets))
