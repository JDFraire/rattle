# SPDX-License-Identifier: Apache-2.0
"""Execute both GPIO paths. Only model DR aliases and write-one-to-clear ISR."""
import hashlib
import json
import struct
from pathlib import Path
from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_PRIMASK,
                               UC_CPU_ARM_CORTEX_M7)
from test import blink, rejects, run
from catalog import OUT, catalog, gates
from native import mir, require
from pac import accessors, assign, driver, gpio, gpio_driver

FULL = 0xffffffff
CCM = 0x400fc068
MUX_GATE = CCM + 16
GPR = 0x400ac068
BASE = [0x401b8000, 0x401bc000, 0x401c0000, 0x401c4000]
FAST = [0x42000000, 0x42004000, 0x42008000, 0x4200c000]


def get(cpu, addr):
    return int.from_bytes(cpu.mem_read(addr, 4), 'little')


def put(cpu, addr, val):
    cpu.mem_write(addr, struct.pack('<I', val))


class Port:
    def __init__(self, cpu, base):
        self.pending = 0
        self.data = 0x55555555

        def effect(u, op, addr, size, value, _):
            offset = addr - base
            require(size == 4 and not offset % 4, (addr, size))
            if op == UC_MEM_WRITE:
                require(offset in (4, 12, 16, 20, 24, 28, 132, 136, 140), offset)
                if offset == 24:
                    self.pending &= ~value
                elif offset == 132:
                    self.data |= value
                elif offset == 136:
                    self.data &= ~value
                elif offset == 140:
                    self.data ^= value
            else:
                require(offset in (4, 8, 12, 16, 20, 24, 28), offset)
                if offset == 24:
                    put(u, addr, self.pending)

        cpu.hook_add(UC_HOOK_MEM_WRITE | UC_HOOK_MEM_READ, effect, begin=base, end=base+4095)


def writes(events):
    return [(a, v) for op, a, size, v in events if op == 'store']


def exercise(route, fast, obj, reference):
    pin, _, signal, mux, _, _, _, pad = route
    mux, pad = int(mux, 0), int(pad, 0)
    index, bit = int(signal[4])-1, int(signal[-2:])
    mask = 1 << bit
    others = FULL ^ mask
    base = (FAST if fast else BASE)[index]
    gpr = GPR + index*4
    ccgr, shift = [(1, 26), (0, 30), (2, 26), (3, 12)][index]
    gate = CCM + ccgr*4
    direction, psr = base+4, base+8
    icr = base + (12 if bit < 16 else 16)
    imr, isr, edge = base+20, base+24, base+28
    pos = 2*(bit % 16)
    untouched = FULL ^ (3 << pos)
    prefix = f'pin{pin}_'
    cpu, call = run([obj], prefix+'open', {base, 0x400fc000, 0x400ac000, 0x401f8000})
    port = Port(cpu, base)
    original, baseline_call = run([reference], prefix+'open', {base, 0x400fc000, 0x400ac000, 0x401f8000})
    snapshots = (MUX_GATE, gate, gpr, mux, pad, direction, psr)

    def compare(fn, arg):
        # Snapshot inputs before the optimized call. Alias stores affect only DR.
        for addr in snapshots:
            put(original, addr, get(cpu, addr))
        expected = baseline_call(prefix+fn, arg)
        actual = call(prefix+fn, arg)
        require(actual == expected, ('MIR differential', pin, fast, fn, arg, actual, expected))
        return actual

    def check(fn, arg, expected):
        if fn in ('read', 'write'):
            result, events = compare(fn, arg)
        else:
            result, events = call(prefix+fn, arg)
        require(result == expected and all(size == 4 for _, _, size, _ in events),
                (pin, fast, fn, arg, result, events))
        return writes(events)

    for mode in (7, 255, FULL):
        require(call(prefix+'open', mode) == (0, []), 'bad mode touched bus')
    require(call(prefix+'arm', 5) == (0, []), 'bad trigger touched bus')
    for invalid in (3, 0x80000000, FULL):
        require(compare('write', invalid) == (0, []), 'bad action touched bus')
    for addr in (gpr, direction, imr, edge, icr):
        put(cpu, addr, FULL)
    put(cpu, gpr, others if fast else FULL)
    put(cpu, MUX_GATE, 0x80000001)
    put(cpu, gate, 0x101)
    for mode, config in enumerate((0x10000, 0x1b000, 0x13000, 48, 48, 0x830, 0x830)):
        trace = check('open', mode, 1)
        require(get(cpu, gate) == (0x101 if fast else 0x101 | (3 << shift)) and
                get(cpu, MUX_GATE) == 0x8000003d, 'clock')
        require(get(cpu, mux) == 5 and get(cpu, pad) == config and
                get(cpu, gpr) == (FULL if fast else others), 'route')
        require(get(cpu, imr) == get(cpu, edge) == others, 'interrupt leak')
        if mode < 3:
            require(get(cpu, direction) == others and not check('write', 2, 0), 'input')
            for word, expected in ((others, 0), (mask, 1)):
                put(cpu, psr, word)
                require(not check('read', 0, expected), 'read mutated state')
            for trigger in range(5):
                port.pending = FULL
                stores = check('arm', trigger, 1)
                require(stores == [(imr, others), (icr, untouched | ((trigger & 3) << pos)),
                                   (edge, FULL if trigger == 4 else others), (isr, mask),
                                   (imr, FULL)], (pin, trigger, stores))
                require(not check('take', 0, 0), 'acknowledged a neighbor')
                port.pending = FULL
                require(check('take', 0, 1) == [(isr, mask)] and port.pending == others,
                        'W1C lost a neighbor')
                require(not check('take', 0, 0), 'double delivery')
            check('disarm', 0, 1)
            port.pending = FULL
            require(not check('take', 0, 0) and port.pending == FULL, 'masked event')
        else:
            require(get(cpu, direction) == FULL and not check('arm', 4, 0)
                    and not check('read', 0, 2), 'output')
            preload = base + (132 if mode in (4, 6) else 136)
            require(trace[-2:] == [(preload, mask), (direction, FULL)], 'preload')
            for action, offset in ((1, 132), (0, 136), (2, 140), (2, 140)):
                before = port.data
                expected = [before & others, before | mask, before ^ mask][action]
                require(check('write', action, 1) == [(base+offset, mask)] and
                        port.data == expected, 'DR alias')
    # Losing a clock or route must not write through a stale handle.
    for addr in (MUX_GATE, gpr, mux, *([] if fast else [gate])):
        saved = get(cpu, addr)
        put(cpu, addr, saved ^ mask if addr == gpr else 0)
        require(not check('write', 1, 0) and not check('read', 0, 2) and not check('close', 0, 0), 'stale')
        put(cpu, addr, saved)
    check('open', 1, 1)
    check('arm', 4, 1)
    port.pending = FULL
    check('close', 0, 1)
    require(get(cpu, pad) == 0 and get(cpu, direction) == get(cpu, imr) == get(cpu, edge)
            == port.pending == others, 'close')
    for fn, result in [('read', 2), ('write', 0), ('arm', 0), ('take', 0), ('close', 0)]:
        require(not check(fn, 0, result), fn)
    check('open', 4, 1)
    check('close', 0, 1)
    require(get(cpu, direction) == others, 'close output')


def pins():
    regs, blocks, routes = catalog()
    clocks = gates(regs)
    bus = mir('bus.rt', OUT/'gpio_test_bus.rtm')
    entries = dict(accessors(regs))
    for pin in (-1, 55, 42, 47, 48, 54):
        rejects(assign, routes, [], [], [pin], [])
    rejects(assign, routes, [], [13], [13], [])
    rejects(assign, routes, [13], [], [13], [])
    rejects(assign, routes, [], [], [13], ['13:LPSPI4_SCK'])
    for expr in ['write_gpio2_psr(1);', 'read_gpio6_dr_set();', 'store32(0x401bc005, 1);']:
        rejects(driver, OUT/'bad_gpio', 'pub unsafe fn bad() { unsafe { '+expr+' } }',
                entries, bus)
    # A familiar function name must not collapse a read or a second write.
    bodies = """
pub unsafe fn pin1_toggle_raw() {
    unsafe { write_gpio6_dr_toggle(read_gpio6_psr()); }
}
pub unsafe fn pin2_toggle_raw() {
    unsafe { write_gpio6_dr_toggle(1); write_gpio6_dr_toggle(2); }
}
"""
    driver(OUT/'fallback', bodies, entries, bus)
    cpu, call = run([OUT/'fallback.o'], 'pin1_toggle_raw', {FAST[0]})
    put(cpu, FAST[0]+8, 7)
    require(call('pin1_toggle_raw')[1] == [('load', FAST[0]+8, 4, 0),
            ('store', FAST[0]+140, 4, 7)], 'folded a read')
    require(writes(call('pin2_toggle_raw')[1]) == [(FAST[0]+140, 1), (FAST[0]+140, 2)],
            'folded two writes')
    # The checked optimization must preserve unusual return values and repeated reads.
    modified = Path('gpio_policy.rt').read_text()+gpio_driver(gpio(routes, 13), True, clocks)
    modified = modified.replace('if action > 2 { 0 }', 'if action > 2 { 42 }').replace(
        'gpio_level(read_gpio7_psr(), 8)', 'read_gpio7_psr() ^ read_gpio7_psr()')
    driver(OUT/'changed', modified, entries, bus, clocks)
    cpu, call = run([OUT/'changed.o'], 'pin13_open', {FAST[1], 0x400fc000, 0x400ac000, 0x401f8000})
    require(call('pin13_write', FULL) == (42, []), 'overrode changed guard')
    require(call('pin13_open', 1)[0] == 1, 'input setup')
    require(call('pin13_read')[1][-2:] == [('load', FAST[1]+8, 4, 0)]*2, 'merged loads')
    profiles = {}
    for n in range(55):
        route = gpio(routes, n, True)
        for fast in (False, True):
            name = 'gpio'+str(int(route[2][4]) + (5 if fast else 0))
            profiles[name] = profiles.get(name, 0) + 1
            require(regs[name+'_isr']['fields']['ISR'][3] == 'oneToClear', name)
            code = (OUT.parent/'gpio_policy.rt').read_text()+gpio_driver(route, fast, clocks)
            driver(OUT/'gpio_case', code, entries, bus, clocks)
            driver(OUT/'gpio_original', code, entries, bus, clocks, fold_gpio=False)
            exercise(route, fast, OUT/'gpio_case.o', OUT/'gpio_original.o')
    return profiles


def firmware(fast, failed=False):
    name = 'gpio_fast' if fast else 'gpio'
    irq = 157 if fast else 86
    led, button = (FAST if fast else BASE)[1::2]
    raw = (OUT/(name+'.hex')).read_bytes()
    with (OUT/(name+'.elf')).open('rb') as stream:
        elf = ELFFile(stream)
        entry = elf['e_entry']
        image = blink.parse_hex(raw, entry)
        symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
        require(image == elf.get_section_by_name('.image').data(), 'wrong HEX')
    flash = 0x60000000
    require(struct.unpack_from('<I', image, 0x1004)[0] == entry, 'IVT')
    vectors = struct.unpack_from('<176I', image, 0x1400)
    handler = vectors[16+irq]
    require(vectors[:2] == (0x20280000, entry) and handler == symbols['gpio_handler'] | 1
            and all(v == symbols['fault'] | 1 for i, v in enumerate(vectors)
                    if i >= 2 and i != 16+irq), 'vectors')
    cpu = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(flash, (len(image)+4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_write(flash, image)
    for page in (0x2027f000, 0xe000e000, 0x400fc000, 0x400ac000, 0x401f8000, led, button):
        cpu.mem_map(page, 4096)
    output, source = Port(cpu, led), Port(cpu, button)
    trace = []

    def watch(u, op, addr, size, value, _):
        if 0x2027f000 <= addr < 0x20280000:
            require(addr >= 0x2027fc00, 'stack overflow')
        elif addr >= 0xe000e000:
            trace.append((addr, size, value))

    cpu.hook_add(UC_HOOK_MEM_WRITE, watch)
    if failed:
        # Simulate a clock gate that never latches. GPIO4 fails after GPIO2 opens.
        bad = MUX_GATE if fast else CCM+12
        cpu.hook_add(UC_HOOK_MEM_READ, lambda u, *_: put(u, bad, 0), begin=bad, end=bad+3)
    stop = symbols['fault' if failed else 'gpio_idle'] & ~1
    cpu.emu_start(entry, stop, count=12000)
    require(cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == 0x20280000,
            'boot stalled')
    bit, offset = 1 << (irq % 32), 4*(irq//32)
    expected = [(0xe000ed08, 4, flash+0x1400), (0xe000e180+offset, 4, bit),
                (0xe000e400+irq, 1, 128), (0xe000e280+offset, 4, bit)]
    if failed:
        require(trace == expected+[expected[1], expected[3]] and cpu.reg_read(UC_ARM_REG_PRIMASK) == 1 and
                get(cpu, led+4) == get(cpu, button+20) == 0, 'partial startup')
        return
    require(trace == expected+[(0xe000e100+offset, 4, bit)] and
            cpu.reg_read(UC_ARM_REG_PRIMASK) == 0, 'NVIC programming')
    require(get(cpu, led+4) == 8 and not output.data & 8 and
            get(cpu, button+28) == get(cpu, button+20) == 16, 'startup')
    # Invoke the vector with a synthetic return address. No exception stacking or NVIC model.
    for event in (0, 16, 0, 16):
        source.pending = event | 32
        before = output.data
        cpu.reg_write(UC_ARM_REG_LR, stop | 1)
        cpu.emu_start(handler, stop, count=4096)
        require(cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == 0x20280000
                and source.pending == 32 and output.data == before ^ (8 if event else 0),
                'handler cleared a neighbor or changed LED incorrectly')
    source.pending = 48
    cpu.reg_write(UC_ARM_REG_LR, stop | 1)
    cpu.emu_start(symbols['gpio_shutdown'] | 1, stop, count=4096)
    require(cpu.reg_read(UC_ARM_REG_PC) == stop and cpu.reg_read(UC_ARM_REG_SP) == 0x20280000
            and trace[-2:] == [expected[1], expected[3]] and source.pending == 32
            and get(cpu, led+4) == get(cpu, button+20) == 0, 'IRQ shutdown')
    return dict(hex_sha256=hashlib.sha256(raw).hexdigest(), image_bytes=len(image),
                irq=irq, injected_handler_calls=4, expected_toggles=2)


if __name__ == '__main__':
    result = dict(profiles=pins(), modes_per_profile=7, triggers_per_input=5,
                  clock_failures_injected=2, physical_validation=False)
    for fast in (False, True):
        firmware(fast, failed=True)
        result['fast' if fast else 'normal'] = firmware(fast)
    report = json.dumps(result, indent=2, sort_keys=True)+'\n'
    (OUT/'gpio.json').write_text(report)
    print(report)
