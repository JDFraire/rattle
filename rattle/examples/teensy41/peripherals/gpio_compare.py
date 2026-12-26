# SPDX-License-Identifier: Apache-2.0
"""Optional fixed-pin comparison. Instruction count is not a cycle estimate."""
import json
from pathlib import Path
import re
import sys
from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_SP
from test import run
from catalog import OUT, catalog, gates
from native import require, mir
from pac import accessors, driver, gpio, gpio_driver


def compare_map(header):
    _, _, routes = catalog()
    section = header.read_text().split('defined(ARDUINO_TEENSY41)', 1)[1].split('#elif', 1)[0]
    for n in range(55):
        _, pad, signal, *_ = gpio(routes, n, True)
        for suffix, expected in [('BIT', str(int(signal[-2:]))),
                                 ('PORTREG', f'GPIO{int(signal[4])+5}_DR'),
                                 ('CONFIG', 'IOMUXC_SW_MUX_CTL_PAD_GPIO_'+pad)]:
            match = re.search(rf'#define CORE_PIN{n}_{suffix}\s+(\S+)', section)
            require(match and match[1] == expected, (n, suffix, expected))


GATE, BANK, MUX, PAD = 0x400fc078, 0x400ac06c, 0x401f8148, 0x401f8338
DIR, PSR = 0x42004004, 0x42004008
ALIASES = (0x42004088, 0x42004084, 0x4200408c)
PAGES = {a & ~4095 for a in (GATE, BANK, MUX, DIR)}
DSB = bytes.fromhex('bff34f8f')


def measure(obj, name, operation):
    cpu, call = run([OUT/obj], name, PAGES, isolated=True)
    with (OUT/'measure.elf').open('rb') as f:
        size = ELFFile(f).get_section_by_name('.text').data_size
    steps, stacks, order = [], [], []

    def step(u, pc, width, _):
        insn = bytes(u.mem_read(pc, width))
        steps.append(insn)
        if insn == DSB:
            order.append('dsb')
        stacks.append(0x20280000 - u.reg_read(UC_ARM_REG_SP))

    def access(u, op, addr, width, val, _):
        if addr & ~4095 in PAGES:
            order.append(addr)

    cpu.hook_add(UC_HOOK_CODE, step)
    cpu.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, access)
    counts = {}

    def case(label, arg, initial, expected, events):
        for addr, value in initial.items():
            cpu.mem_write(addr, value.to_bytes(4, 'little'))
        order.clear()
        steps.clear()
        result, trace = call(name, arg)
        require(trace == events and (expected is None or result == expected),
                (name, label, result, trace))
        require(order == [v for _, addr, _, _ in events for v in (addr, 'dsb')],
                (name, label, order))
        counts[label] = len(steps)

    if operation == 'toggle':
        case('toggle', 0, {}, None, [('store', ALIASES[2], 4, 8)])
    else:
        writing = operation == 'write'
        valid = {GATE: 0x8000003c, BANK: 0x28, MUX: 5, PAD: 48 if writing else 0x10000,
                 DIR: 0x28 if writing else 0x20}
        reads = [('load', a, 4, 0) for a in valid]
        if writing:
            for i, label in enumerate(('low', 'high', 'toggle')):
                case(label, i, valid, 1, reads+[('store', ALIASES[i], 4, 8)])
            case('invalid', 0xffffffff, valid, 0, [])
        else:
            for i, label in enumerate(('low', 'high')):
                case(label, 0, valid | {PSR: 32+8*i}, i, reads+[('load', PSR, 4, 0)])
        for i, (label, bad) in enumerate(zip(('clock', 'bank', 'mux', 'pad', 'direction'),
                                            (0x38, 32, 4, 0, valid[DIR] ^ 8))):
            case('reject_'+label, 2, valid | {list(valid)[i]: bad}, 0 if writing else 2, reads[:i+1])
    return dict(instructions=counts, max_stack_bytes=max(stacks), isolated_text_bytes=size)


def compare(op, actual, control):
    for key in ('max_stack_bytes', 'isolated_text_bytes'):
        require(actual[key] <= control[key], (op, key, actual, control))
    for label, count in control['instructions'].items():
        got = actual['instructions'][label]
        require(got <= count, (op, label, got, count))
        if label in ('toggle', 'low', 'high'):
            require(got < count, ('lost measured gain', op, label, got, count))


if __name__ == '__main__':
    compare_map(Path(sys.argv[1]))
    regs, _, routes = catalog()
    clocks = gates(regs)
    text = Path('gpio_policy.rt').read_text()+gpio_driver(gpio(routes, 13), True, clocks)
    driver(OUT/'gpio_baseline', text, dict(accessors(regs)), mir('bus.rt', OUT/'compare.rtm'),
           clocks, fold_gpio=False)
    report = dict(pins_matched=55, compact_experiment=measure('gpio_compact.o', 'small', 'toggle'))
    for op in ('toggle', 'write', 'read'):
        symbol = 'pin13_'+op+('_raw' if op == 'toggle' else '')
        report[op] = dict(unoptimized=measure('gpio_baseline.o', symbol, op),
                          rattle=measure('gpio_fast.o', symbol, op),
                          controls={opt: measure(f'gpio_control_{opt}.o', 'control_'+op, op)
                                    for opt in ('O2', 'O3', 'Os')})
        for control in report[op]['controls'].values():
            compare(op, report[op]['rattle'], control)
    text = json.dumps(report, indent=2)+'\n'
    (OUT/'gpio_compare.json').write_text(text)
    print(text)
