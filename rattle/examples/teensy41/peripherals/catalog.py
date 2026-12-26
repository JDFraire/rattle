# SPDX-License-Identifier: Apache-2.0
"""Generate a pin and register index from two versioned, checked NXP files."""
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
from xml.etree import ElementTree as ET

OUT = Path('out')
FILES = {
    'fsl_clock.h': ('mcux-sdk/8a289764d763ad06e0c3a05c885644ed98b970af/devices/MIMXRT1062/drivers/',
                    '5b6f05d72e3e323277c80a8f8f9854d1716f16e998eb118480b64a02f03b179b'),
    'MIMXRT1062.xml': ('mcux-soc-svd/a7d2076d9942a57f23e5e163596b2796ed61eeb5/MIMXRT1062/',
                       '94491bee4627712fccb94c3c01a919cfb86b27f42927223a0322841403c572c3'),
    'fsl_iomuxc.h': ('mcux-sdk/8a289764d763ad06e0c3a05c885644ed98b970af/devices/MIMXRT1062/drivers/',
                     'f5407a4cb8f44ce1cdd313f4be9ea0e3c68a2967fbd379a7675e4b9ae857ccd8'),
}
# Pin order on Teensy 4.1. 42..47 share the SD socket, 48..54 the memory footprint.
PADS = """AD_B0_03 AD_B0_02 EMC_04 EMC_05 EMC_06 EMC_08 B0_10 B1_01 B1_00 B0_11
B0_00 B0_02 B0_01 B0_03 AD_B1_02 AD_B1_03 AD_B1_07 AD_B1_06 AD_B1_01 AD_B1_00
AD_B1_10 AD_B1_11 AD_B1_08 AD_B1_09 AD_B0_12 AD_B0_13 AD_B1_14 AD_B1_15 EMC_32 EMC_31
EMC_37 EMC_36 B0_12 EMC_07 B1_13 B1_12 B1_02 B1_03 AD_B1_12 AD_B1_13 AD_B1_04 AD_B1_05
SD_B0_03 SD_B0_02 SD_B0_01 SD_B0_00 SD_B0_05 SD_B0_04 EMC_24 EMC_27 EMC_28 EMC_22 EMC_26 EMC_25 EMC_29""".split()


def fetch():
    OUT.mkdir(exist_ok=True)
    for name, (path, digest) in FILES.items():
        dst = OUT/name
        if not dst.exists():
            tmp = OUT/(name+'.part')
            url = 'https://raw.githubusercontent.com/nxp-mcuxpresso/'+path+name
            subprocess.run(['curl', '-fsSL', '--proto', '=https', '--retry', '2', url, '-o', tmp],
                           check=True)
            if hashlib.sha256(tmp.read_bytes()).hexdigest() != digest:
                raise ValueError(name)
            tmp.replace(dst)
        if hashlib.sha256(dst.read_bytes()).hexdigest() != digest:
            raise ValueError('corrupt cache: ' + name)


def expand(nodes, base, prefix):
    for node in nodes:
        if node.tag not in ('cluster', 'register'):
            continue
        count = int(node.findtext('dim', '1'))
        stride = int(node.findtext('dimIncrement', '0'), 0)
        indices = node.findtext('dimIndex')
        labels = indices.split(',') if indices else list(map(str, range(count)))
        if len(labels) != count:
            raise ValueError(labels)
        for i, label in enumerate(labels):
            name = node.findtext('name').replace('[%s]', '_%s').replace('%s', label)
            addr = base + int(node.findtext('addressOffset'), 0) + i*stride
            full = prefix + name.lower()
            if node.tag == 'cluster':
                yield from expand(node, addr, full+'_')
                continue
            bits = int(node.findtext('size'))
            mode = node.findtext('access')
            if bits not in (8, 16, 32) or addr % (bits//8) or not re.fullmatch('[a-z0-9_]+', full):
                raise ValueError((full, addr, bits))
            fields = {f.findtext('name'): [int(f.findtext('bitOffset')), int(f.findtext('bitWidth')),
                                           f.findtext('access'), f.findtext('modifiedWriteValues')]
                      for f in node.findall('fields/field')}
            yield full, dict(address=addr, bits=bits, access=mode, fields=fields)


def catalog():
    fetch()
    tree = ET.parse(OUT/'MIMXRT1062.xml')
    devices = {p.findtext('name'): p for p in tree.findall('./peripherals/peripheral')}
    regs, blocks = {}, {}
    for name, node in devices.items():
        base = int(node.findtext('baseAddress'), 0)
        irqs = [(t.findtext('name'), int(t.findtext('value'))) for t in node.findall('interrupt')]
        while node.find('registers') is None:
            node = devices[node.attrib['derivedFrom']]
        group = list(expand(node.find('registers'), base, name.lower()+'_'))
        blocks[name] = dict(base=base, interrupts=irqs, count=len(group))
        for key, reg in group:
            if key in regs:
                raise ValueError(key)
            regs[key] = dict(block=name, **reg)
    routes = []
    for line in (OUT/'fsl_iomuxc.h').read_text().splitlines():
        m = re.fullmatch(r'#define IOMUXC_GPIO_(\w+)\s+([0-9A-Fa-fxU, ]+)', line.strip())
        if not m:
            continue
        for pin, pad in enumerate(PADS):
            if m[1].startswith(pad+'_'):
                mux, mode, daisy, sel, ctl = [int(x.strip().rstrip('U'), 0) for x in m[2].split(',')]
                for kind, value in [('mux_ctl', mux), ('pad_ctl', ctl)]:
                    if regs[f'iomuxc_sw_{kind}_pad_gpio_{pad.lower()}']['address'] != value:
                        raise ValueError((pin, kind))
                routes.append((pin, pad, m[1][len(pad)+1:], *map(hex, (mux, mode, daisy, sel, ctl))))
                break
    return regs, blocks, sorted(routes)


def gates(regs):
    clocks = {}
    pattern = r'kCLOCK_(\w+)\s*=\s*\((\d)U << 8U\) \| CCM_CCGR(\d)_CG(\d+)_SHIFT'
    for name, bank, declared, gate in re.findall(pattern, (OUT/'fsl_clock.h').read_text()):
        reg = 'ccm_ccgr'+bank
        field = regs[reg]['fields']['CG'+gate]
        if bank != declared or field[:2] != [2*int(gate), 2]:
            raise ValueError(name)
        clocks[name.lower()] = [reg, 3 << field[0]]
    if len(clocks) != 119:
        raise ValueError(len(clocks))
    return clocks


def reserve(routes, requests, shared=False):
    selected, pins, signals, selectors = [], set(), set(), set()
    for request in requests:
        number, signal = request.split(':')
        pin = int(number)
        if pin >= 42 and not shared:
            raise ValueError('check SD / memory use before assigning pin '+number)
        hit = [r for r in routes if r[0] == pin and r[2] == signal]
        if len(hit) != 1:
            raise ValueError('invalid or ambiguous pin function: '+request)
        selector = int(hit[0][5], 0)
        if pin in pins or signal in signals or (selector and selector in selectors):
            raise ValueError('conflicting pin, signal or input selector: '+request)
        pins.add(pin)
        signals.add(signal)
        selectors.add(selector)
        selected.append(hit[0])
    return selected


if __name__ == '__main__':
    regs, blocks, routes = catalog()
    for filename, data in [('registers', regs), ('blocks', blocks), ('clocks', gates(regs))]:
        (OUT/(filename+'.json')).write_text(json.dumps(data, indent=2)+'\n')
    with (OUT/'pins.csv').open('w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow('pin pad signal mux mode input select control'.split())
        writer.writerows(routes)
    print(len(blocks), 'blocks,', len(regs), 'registers,', len(routes), 'pin functions')
