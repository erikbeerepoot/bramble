"""Check the exported load switch netlist against the design rules in plans/ac_load_switch.md.

  kicad-cli sch export netlist -o /tmp/load_switch.net bramble_load_switch.kicad_sch
  python3 verify_netlist.py /tmp/load_switch.net
"""
import re
import sys


class Lookup(dict):
    """Missing pins/nets read as empty so one wiring error reports instead of crashing."""

    def __init__(self, default, *args):
        super().__init__(*args)
        self.default = default

    def __missing__(self, key):
        return self.default


s = open(sys.argv[1]).read()
nets = Lookup([])
for m in re.finditer(r'\(net \(code "?\d+"?\) \(name "([^"]+)"\)(.*?)\)\s*(?=\(net \(code|\)\s*\)\s*$)', s, re.S):
    nets[m.group(1).lstrip('/')] = sorted(r + '.' + p for r, p in re.findall(r'\(ref "([^"]+)"\) \(pin "([^"]+)"\)', m.group(2)))
net_of = Lookup('', {pin: name for name, pins in nets.items() for pin in pins})
components = {}
for m in re.finditer(r'\(comp \(ref "([^"]+)"\)(.*?)\(sheetpath', s, re.S):
    fields = dict(re.findall(r'\(field \(name "([^"]+)"\)\s*"([^"]*)"\)', m.group(2)))
    value = re.search(r'\(value "([^"]*)"\)', m.group(2))
    fields['Value'] = value.group(1) if value else ''
    components[m.group(1)] = fields

bad = 0


def check(condition, message):
    global bad
    if not condition:
        print('FAIL', message)
        bad += 1


CHANNELS = range(1, 9)
CHIPS = range(1, 5)
TP = {name: ref for ref, fields in components.items() if ref.startswith('TP')
      for name in [net_of[ref + '.1']]}


def only(net, expected, message):
    check(nets[net] == sorted(expected), '%s: %s is %s, expected %s' % (message, net, nets[net], sorted(expected)))


def with_tp(net, pins):
    return pins + ([TP[net] + '.1'] if net in TP else [])


# --- Ribbon J7 (plan table) ----------------------------------------------------
ribbon = {'1': '+3V3', '2': 'BRAMBLE_5V', '3': 'V_COIL_SENSE', '5': 'METER_ZX', '6': 'METER_IRQ', '7': 'SPI_MOSI',
          '8': 'SPI_SCK', '9': 'EXPANDER_CS', '10': 'SPI_MISO', '12': 'GND'}
for pin in map(str, range(1, 13)):
    net = net_of['J1.' + pin]
    if pin in ribbon:
        check(net == ribbon[pin], 'J1 pin %s is %s, expected %s' % (pin, net, ribbon[pin]))
    else:
        check(net.startswith('unconnected-'), 'J1 pin %s should be NC, is %s' % (pin, net))

# --- One SPI bus: shared SCK / MOSI / MISO, expander CS from the ribbon -----------
only('SPI_SCK', with_tp('SPI_SCK', ['J1.8', 'U5.12'] + ['U%d.25' % k for k in CHIPS]), 'shared SCK')
only('SPI_MOSI', with_tp('SPI_MOSI', ['J1.7', 'U5.13'] + ['U%d.27' % k for k in CHIPS]), 'shared MOSI')
only('SPI_MISO', with_tp('SPI_MISO', ['J1.10', 'U5.14', 'R4.2'] + ['U%d.26' % k for k in CHIPS]), 'shared MISO')
check(net_of['R4.1'] == '+3V3', 'MISO idle pull-up')
only('EXPANDER_CS', with_tp('EXPANDER_CS', ['J1.9', 'U5.11', 'R8.2']), 'expander CS')
check(net_of['R8.1'] == '+3V3', 'expander CS pull-up')

# --- Expander port A: coil gates only -----------------------------------------------
for index, channel in enumerate(CHANNELS):
    pin = 'U5.%d' % (21 + index)  # GPA0..GPA7
    only(net_of[pin], [pin, 'Q1%d.1' % channel, 'R6%d.1' % channel, 'R5%d.1' % channel],
         'GPA%d drives only coil %d gate (+ pull-down, LED)' % (index, channel))
    check(net_of['R6%d.2' % channel] == 'GND', 'Q1%d gate pull-down to GND' % channel)
    check(net_of['Q1%d.2' % channel] == 'GND', 'Q1%d source GND' % channel)
    coil = net_of['Q1%d.3' % channel]
    only(coil, ['Q1%d.3' % channel, 'J2%d.2' % channel, 'D4%d.2' % channel], 'coil %d node' % channel)
    check(net_of['J2%d.1' % channel] == 'V_COIL' and net_of['D4%d.1' % channel] == 'V_COIL',
          'coil %d +V_COIL and flyback' % channel)
    check(nets[net_of['R5%d.2' % channel]] == sorted(['R5%d.2' % channel, 'D5%d.2' % channel])
          and net_of['D5%d.1' % channel] == 'GND', 'coil %d LED on the logic side' % channel)

# --- Expander port B: meter CS (unique, pulled up), meter RESET, spares ---------------
cs_nets = []
for chip in CHIPS:
    pin = 'U5.%d' % chip  # GPB0..GPB3
    net = net_of[pin]
    cs_nets.append(net)
    only(net, [pin, 'U%d.28' % chip, 'R9%d.2' % chip], 'GPB%d is only meter %d CS + pull-up' % (chip - 1, chip))
    check(net_of['R9%d.1' % chip] == '+3V3', 'meter %d CS pull-up to +3V3' % chip)
check(len(set(cs_nets)) == 4, 'meter chip selects must be unique: %s' % cs_nets)
only('METER_RESET', ['U5.5', 'R6.1'] + ['U%d.2' % k for k in CHIPS], 'GPB4 = shared meter RESET')
check(net_of['R6.2'] == 'GND', 'meter RESET pull-down (held in reset until released)')
for index, pin in enumerate(('6', '7', '8')):
    net = net_of['U5.' + pin]
    only(net, with_tp(net, ['U5.' + pin]), 'GPB%d spare goes only to a test point' % (5 + index))
    check(net in TP, 'GPB%d spare needs a test point' % (5 + index))
check(all(net_of['U5.%d' % p] == 'GND' for p in (15, 16, 17)), 'MCP23S17 hardware address 0')
check(nets[net_of['U5.18']] == sorted(['U5.18', 'R7.2']) and net_of['R7.1'] == '+3V3', 'MCP23S17 RESET pull-up')
check(net_of['U5.9'] == '+3V3' and net_of['U5.10'] == 'GND', 'MCP23S17 supply')

# --- Meter IRQ / ZX ------------------------------------------------------------------
only('METER_IRQ', with_tp('METER_IRQ', ['J1.6', 'R5.2'] + ['D1%d.2' % k for k in CHIPS]), 'IRQ diode-OR')
check(net_of['R5.1'] == '+3V3', 'IRQ pull-up')
for chip in CHIPS:
    only(net_of['U%d.22' % chip], ['U%d.22' % chip, 'D1%d.1' % chip], 'meter %d IRQ only into its diode' % chip)
only('METER_ZX', with_tp('METER_ZX', ['J1.5', 'U1.1']), 'METER_ZX from meter 1')

# --- Meters: supplies, straps, clock, voltage channel --------------------------------
for chip in CHIPS:
    u = 'U%d.' % chip
    for pin, net in (('17', '+3V3'), ('7', '+3V3'), ('8', '+3V3'), ('14', 'GND'), ('4', 'GND'), ('16', 'GND'),
                     ('29', 'GND')):
        check(net_of[u + pin] == net, 'U%d pin %s must be %s' % (chip, pin, net))
    for pin, name in (('15', 'VINTA'), ('3', 'VINTD'), ('13', 'REF')):
        caps = [p for p in nets[net_of[u + pin]] if p.startswith('C')]
        check(len(caps) == 2, 'U%d %s needs 4.7uF || 100nF: %s' % (chip, name, caps))
    for pin in ('18', '19'):
        net = nets[net_of[u + pin]]
        check(any(p.startswith('Y%d.' % chip) for p in net) and len([p for p in net if p.startswith('C')]) == 1,
              'U%d pin %s crystal + load cap' % (chip, pin))
    only(net_of[u + '12'], [u + '12', 'R7%d.2' % chip, 'C3%d.1' % chip], 'U%d VP filter' % chip)
    check(net_of['R7%d.1' % chip] == 'VOLTAGE_SENSE', 'U%d VP from VOLTAGE_SENSE' % chip)
    only(net_of[u + '11'], [u + '11', 'R8%d.2' % chip, 'C4%d.1' % chip], 'U%d VN filter' % chip)
    check(net_of['R8%d.1' % chip] == 'GND', 'U%d VN filter returns to GND' % chip)

# --- Current front ends: channel 2k-1 -> IA, 2k -> IB of meter k ----------------------
for channel in CHANNELS:
    chip = (channel + 1) // 2
    positive_pin, negative_pin = ('5', '6') if channel % 2 else ('9', '10')
    c = str(channel)
    check(net_of['J1%s.1' % c] == 'CURRENT_%s_POSITIVE' % c and net_of['J1%s.2' % c] == 'CURRENT_%s_NEGATIVE' % c,
          'CT %s terminal' % c)
    check({'R1%s.1' % c, 'D2%s.1' % c, 'D3%s.2' % c, 'R3%s.1' % c} <= set(nets['CURRENT_%s_POSITIVE' % c]),
          'ch%s positive leg' % c)
    check({'R2%s.2' % c, 'D2%s.2' % c, 'D3%s.1' % c, 'R4%s.1' % c} <= set(nets['CURRENT_%s_NEGATIVE' % c]),
          'ch%s negative leg' % c)
    check(net_of['R1%s.2' % c] == 'GND' and net_of['R2%s.1' % c] == 'GND', 'ch%s burden centre tap on GND' % c)
    only(net_of['U%d.%s' % (chip, positive_pin)], ['U%d.%s' % (chip, positive_pin), 'R3%s.2' % c, 'C1%s.1' % c],
         'ch%s -> U%d pin %s' % (c, chip, positive_pin))
    only(net_of['U%d.%s' % (chip, negative_pin)], ['U%d.%s' % (chip, negative_pin), 'R4%s.2' % c, 'C2%s.1' % c],
         'ch%s -> U%d pin %s' % (c, chip, negative_pin))

# --- Mains isolation ------------------------------------------------------------
mains_parts = {'J3', 'F1', 'R101', 'R102', 'R103', 'R104', 'T1'}
for name, pins in nets.items():
    refs = {p.split('.')[0] for p in pins}
    if name.startswith('MAINS_') or 'T1.1' in pins or 'T1.2' in pins:
        check(name.startswith('MAINS_'), 'mains net without MAINS_ name: %s' % name)
        check(refs <= mains_parts and 'T1.3' not in pins and 'T1.4' not in pins,
              'mains net %s touches %s' % (name, sorted(refs - mains_parts)))
    elif refs & (mains_parts - {'T1'}):
        check(False, 'SELV net %s touches a mains part: %s' % (name, pins))
check(net_of['T1.3'] == 'VOLTAGE_SENSE' and net_of['T1.4'] == 'GND', 'ZMPT secondary')
check(net_of['R105.1'] == 'VOLTAGE_SENSE' and net_of['R105.2'] == 'GND', 'ZMPT secondary burden')

# --- Coil supply input + sense ------------------------------------------------------
check(nets['VIN'] == ['J2.1', 'Q1.2'] and net_of['J2.2'] == 'GND', 'coil supply input')
check(net_of['Q1.3'] == 'V_COIL', 'Q1 source on V_COIL')
only('V_COIL_SENSE', ['C4.1', 'J1.3', 'R2.2', 'R3.1'], 'V_COIL sense divider')
check(net_of['R2.1'] == 'V_COIL' and net_of['R3.2'] == 'GND', 'V_COIL sense divider ends')

# --- Bramble 5 V buck (LMR16006 Figure 9) onto J7 pin 2 ------------------------------
check(net_of['F2.1'] == 'V_COIL' and net_of['F2.2'] == 'BUCK_INPUT', 'buck input fused from V_COIL')
only('BUCK_INPUT', ['F2.2', 'U6.5', 'C201.1', 'R201.1'], 'buck input')
only('BUCK_ENABLE', ['U6.4', 'R201.2'], 'buck SHDN pull-up')
only('BUCK_BOOT', ['U6.1', 'C202.1'], 'buck boot cap')
only('BUCK_SWITCH', ['U6.6', 'C202.2', 'D201.1', 'L201.1'], 'buck switch node')
only('BUCK_FEEDBACK', ['U6.3', 'R202.2', 'R203.1'], 'buck feedback divider')
check(net_of['U6.2'] == 'GND' and net_of['D201.2'] == 'GND' and net_of['R203.2'] == 'GND', 'buck grounds')
only('BRAMBLE_5V', with_tp('BRAMBLE_5V', ['L201.2', 'R202.1', 'C203.1', 'C204.1', 'D202.1', 'J1.2']), 'Bramble 5 V')
check(net_of['D202.2'] == 'GND' and components.get('D202', {}).get('Value') == '1SMA5919BT3G',
      'BRAMBLE_5V zener clamp (5.6 V) to GND')
feedback = 0.765 * (1 + 54.9 / 10)
check(components.get('R202', {}).get('Value') == '54.9k' and components.get('R203', {}).get('Value') == '10k'
      and 4.85 < feedback < 5.15, 'buck output %.2f V' % feedback)

# --- LCSC on every BOM part, Channel / Populate fields --------------------------------
for ref, fields in sorted(components.items()):
    if ref.startswith(('TP', 'H')):
        continue
    check(re.fullmatch(r'C\d+', fields.get('LCSC', '')), '%s has no LCSC number' % ref)
populate = {}
for c in CHANNELS:
    for ref in ['J1%d', 'R1%d', 'R2%d', 'R3%d', 'R4%d', 'C1%d', 'C2%d', 'D2%d', 'D3%d',
                'Q1%d', 'R5%d', 'R6%d', 'D4%d', 'D5%d', 'J2%d']:
        populate[ref % c] = (str(c), c <= 2)
for k in CHIPS:
    for ref in ['U%d', 'Y%d', 'D1%d', 'R7%d', 'R8%d'] + ['C%d%%d' % i for i in range(3, 15)]:
        populate[ref % k] = ('%d-%d' % (2 * k - 1, 2 * k), k == 1)
for ref, (channel, always) in populate.items():
    fields = components.get(ref, {})
    check(fields.get('Channel') == channel, '%s should carry Channel=%s' % (ref, channel))
    check(fields.get('Populate', '').startswith('always' if always else 'optional'),
          '%s should be Populate=%s' % (ref, 'always' if always else 'optional'))

print('meter chip selects: %s' % cs_nets)
print('NETLIST', 'PASS' if bad == 0 else 'FAIL (%d)' % bad)
sys.exit(1 if bad else 0)
