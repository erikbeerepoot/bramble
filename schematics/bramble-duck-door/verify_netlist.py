import re,sys
s=open(sys.argv[1]).read()
nets={}
for m in re.finditer(r'\(net \(code "?\d+"?\) \(name "([^"]+)"\)(.*?)\)\s*(?=\(net \(code|\)\s*\)\s*$)',s,re.S):
    nets[m.group(1).lstrip('/')]=sorted(r+'.'+p for r,p in re.findall(r'\(ref "([^"]+)"\) \(pin "([^"]+)"\)',m.group(2)))
expected={
 'VIN':['J2.1','Q1.3'],'GATE':['D2.2','Q1.1','R1.1'],
 'VM':['C1.1','C2.1','C3.1','D1.1','D2.1','Q1.2','R5.1','TP1.1','U1.5'],
 'IN1':['J1.10','U1.3'],'IN2':['J1.8','U1.2'],'VREF':['C5.1','R3.2','R4.1','U1.4'],
 'I_SENSE':['C4.1','J1.6','R2.1','TP2.1','U1.1'],'MOTOR_A':['J3.1','TP3.1','U1.6'],'MOTOR_B':['J3.2','TP4.1','U1.8'],
 'LIMIT_OPEN_SW':['D3.1','J4.1','R7.2','R8.1'],'LIMIT_OPEN':['C7.1','J1.9','R8.2'],
 'LIMIT_CLOSED_SW':['D4.1','J5.1','R10.1','R9.2'],'LIMIT_CLOSED':['C8.1','J1.7','R10.2'],
 'VM_SENSE':['C6.1','J1.4','R5.2','R6.1'],'+3V3':['C9.1','J1.1','R3.1','R7.1','R9.1'],
 'GND':sorted(['C9.2','J2.2','R1.2','D1.2','C1.2','C2.2','C3.2','U1.7','U1.9','R2.2','C4.2','R4.2','C5.2','J4.2','J5.2','D3.2','D4.2','C7.2','C8.2','J1.12','R6.2','C6.2','TP5.1']),
}
bad=0
for n,e in expected.items():
    if nets.get(n)!=sorted(e): print('MISMATCH',n,nets.get(n),'expected',sorted(e)); bad+=1
extra=[n for n in nets if n not in expected and not n.startswith('unconnected-(J1-Pin_')]
if extra: print('UNEXPECTED NETS',extra); bad+=1
print('NETLIST', 'PASS' if bad==0 else 'FAIL')
