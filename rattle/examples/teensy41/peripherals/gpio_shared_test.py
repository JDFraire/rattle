# SPDX-License-Identifier: Apache-2.0
"""Run the linked manager, using synthetic exception entry and modeled NVIC aliases."""
import hashlib
import json
import random
import struct
from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_ARM_REG_PRIMASK,
                               UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                               UC_CPU_ARM_CORTEX_M7)
from gpio_test import BASE, FAST, CCM, MUX_GATE, FULL, Port, blink, get, put, require, OUT
from catalog import catalog
from pac import gpio

FLASH, RAM, STACK, END = 0x60000000, 0x2027f000, 0x2027fc00, 0x20280000
ISER, IPR = 0xe000e100, 0xe000e400
IRQS = list(range(80, 88))+[157]


class Machine:
    def __init__(self, demo=False):
        name = 'gpio_shared' if demo else 'gpio_all'
        with (OUT/(name+'.elf')).open('rb') as stream:
            elf = ELFFile(stream)
            self.entry = elf['e_entry']
            image = elf.get_section_by_name('.image').data()
            self.sym = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
            self.size = len(image)
            self.ram = elf.get_section_by_name('.gpio_ram').data_size
            require(self.sym['gpio_state'] == RAM and self.sym['gpio_state_end'] == RAM+self.ram
                    and RAM+self.ram <= STACK, 'manager overlaps stack')
        if demo:
            raw = (OUT/'gpio_shared.hex').read_bytes()
            self.digest = hashlib.sha256(raw).hexdigest()
            require(image == blink.parse_hex(raw, self.entry), 'HEX discrepancy')
        require(struct.unpack_from('<I', image, 0x1004)[0] == self.entry, 'entry')
        self.vectors = struct.unpack_from('<176I', image, 0x1400)
        for i in range(160):
            symbol = f'irq{i}' if i in IRQS else 'fault'
            require(self.vectors[16+i] == self.sym[symbol] | 1, ('vector mismatch', i))
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        u.mem_map(FLASH, (len(image)+4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
        u.mem_write(FLASH, image)
        for page in (RAM, 0xe000e000, 0x400fc000, 0x400ac000, 0x401f8000, *BASE, *FAST):
            u.mem_map(page, 4096)
        self.port = {addr: Port(u, addr) for addr in BASE+FAST}
        self.enabled, self.pending = set(), set()
        self.log = []
        self.low = END

        def memory(cpu, op, addr, size, value, _):
            if RAM <= addr < END:
                if addr < STACK:
                    require(addr+size <= RAM+self.ram and cpu.reg_read(UC_ARM_REG_PRIMASK),
                            ('unsafe state', hex(addr)))
                else:
                    self.low = min(self.low, addr)
                return
            if FLASH <= addr < FLASH+self.size:
                return
            require(cpu.reg_read(UC_ARM_REG_PRIMASK), ('unprotected MMIO', hex(addr)))
            if op == UC_MEM_WRITE:
                self.log.append((addr, value))
            for offset, bits in [(0, self.enabled), (256, self.pending)]:
                for action in (0, 128):
                    diff = addr - ISER - offset - action
                    if 0 <= diff < 20:
                        first = 8*diff
                        if op == UC_MEM_WRITE:
                            for n in range(32):
                                if value & (1 << n):
                                    (bits.discard if action else bits.add)(first+n)
                        else:
                            put(cpu, addr, sum(1 << i for i in range(32) if first+i in bits))

        u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, memory)

    def invoke(self, name, *args, masked=0):
        u = self.u
        self.log.clear()
        addr = (self.sym[name if name.startswith('resource_') else 'gpio_'+name]
                if isinstance(name, str) else self.vectors[16+name])
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            u.reg_write(reg, value)
        u.reg_write(UC_ARM_REG_PRIMASK, masked)
        u.reg_write(UC_ARM_REG_SP, END)
        u.reg_write(UC_ARM_REG_LR, 0x80001)
        u.emu_start(addr | 1, 0x80000, count=40000)
        require(u.reg_read(UC_ARM_REG_PC) == 0x80000 and u.reg_read(UC_ARM_REG_SP) == END
                and u.reg_read(UC_ARM_REG_PRIMASK) == masked, ('ABI', name, args))
        return u.reg_read(UC_ARM_REG_R0)

    def start(self, fail=False):
        u = self.u
        u.mem_write(RAM, b'\xa5'*self.ram)
        target = self.sym['shared_fault' if fail else 'shared_idle']
        u.emu_start(self.entry, target, count=50000)
        require(u.reg_read(UC_ARM_REG_PC) == target and u.reg_read(UC_ARM_REG_SP) == END
                and u.reg_read(UC_ARM_REG_PRIMASK) == int(fail), 'boot')


def boot():
    m = Machine(True)
    m.start()
    require(m.enabled == {157} and get(m.u, FAST[3]+20) == 16 and
            get(m.u, FAST[0]+20) == 8, 'demo setup')
    # The simulated call to gpio_tick uses the three fresh tickets.
    for left, right in ((16, 8), (16, 0), (0, 8), (0, 0)):
        m.port[FAST[3]].pending = left
        m.port[FAST[0]].pending = right
        before = m.port[FAST[1]].data
        m.invoke(157)
        require(m.invoke('tick', 2, 3, 1) == 1 and
                m.port[FAST[1]].data == before ^ (8 if bool(left) != bool(right) else 0), 'demo')
    require(not m.invoke('claim', 42, 1, 1) and not m.invoke('claim', 4, 0, 0), 'outside plan')
    bad = Machine(True)
    bad.enabled.add(157)
    bad.start(True)
    require(bad.enabled == {157} and get(bad.u, MUX_GATE) == 0 and
            all(get(bad.u, bad.sym['slots']+16*n) == 0 for n in (0, 2, 13)), 'rollback')
    return dict(hex_sha256=m.digest, image_bytes=m.size, state_bytes=m.ram,
                observed_stack_bytes=END-m.low)


def check_map():
    # Independent expected layout from IMXRT1060RM rev. 3, section 12.6.1.1.
    regs, _, _ = catalog()
    layout = dict(dr=0, gdir=4, psr=8, icr1=12, icr2=16, imr=20, isr=24, edge_sel=28,
                  dr_set=132, dr_clear=136, dr_toggle=140)
    for n, base in zip((1, 2, 3, 4, 6, 7, 8, 9), BASE+FAST):
        for name, offset in layout.items():
            reg = regs[f'gpio{n}_{name}']
            access = 'read-only' if offset == 8 else 'write-only' if offset >= 132 else 'read-write'
            require((reg['address'], reg['bits'], reg['access']) == (base+offset, 32, access),
                    (n, name, 'layout'))
            coverage = 0
            for bit, width, mode, effect in reg['fields'].values():
                field = ((1 << width)-1) << bit
                require(not coverage & field and mode == access and
                        effect == ('oneToClear' if name == 'isr' else None), (n, name, 'field'))
                coverage |= field
            require(coverage == FULL, (n, name, 'reserved bits'))
    return len(layout)*8


def all_routes():
    _, _, routes = catalog()
    m = Machine()
    do, u = m.invoke, m.u
    rng = random.Random(1062)
    last = {}
    for fast in (0, 1):
        keys, bits, vectors = {}, {}, {}
        for n in range(55):
            channel = gpio(routes, n, True)[2]
            bank, bit = int(channel[4])-1, int(channel[-2:])
            base = (FAST if fast else BASE)[bank]
            bits[n] = base, 1 << bit
            vectors[n] = 157 if fast else 80+bank*2+bit//16
        require(set(vectors.values()) == ({157} if fast else set(IRQS[:-1])), 'coverage')
        for irq in IRQS:
            u.mem_write(IPR+irq, b'\x50')
        for n in range(55):
            key = keys[n] = do('claim', n, fast, n % 3, masked=n%2)
            require(key and key != last.get(n), ('claim', n, fast))
            require(not do('claim', n, fast ^ 1, 2) and not m.log, 'cross-bank collision')
            require(not do('claim', n, fast, 3) and not m.log, 'same-bank collision')
            require(do('listen', n, key, 4, 128, masked=1), ('listen', n))
            require(not do('listen', n, key, 2, 128) and not m.log, 'double subscription')
            if n in last:
                require(not do('release', n, last[n]) and not m.log, 'stale owner')
        require(m.enabled == set(vectors.values()), 'enabled vector set')
        # Include unowned status bits and assert one W1C per active bank.
        for base in (FAST if fast else BASE):
            m.port[base].pending = FULL
        for irq in sorted(m.enabled):
            expected = {}
            for n, (addr, mask) in bits.items():
                if vectors[n] == irq:
                    expected[addr+24] = expected.get(addr+24, 0) | mask
            prior = {a: m.port[a-24].pending for a in expected}
            do(irq)
            require(m.log == sorted(expected.items()), ('wrong W1C', irq, m.log, expected))
            require(all(m.port[a-24].pending == (prior[a] & ~mask) for a, mask in expected.items()),
                    'lost foreign flags')
        for n, key in keys.items():
            require(do('events', n, key) == 1 and do('events', n, key) == 0, ('mailbox', n))
        order = list(keys)
        rng.shuffle(order)
        for n in order:
            irq = vectors[n]
            m.pending.add(irq)
            require(do('release', n, keys[n], masked=n%2), ('release', n))
            del vectors[n]
            remain = irq in vectors.values()
            require((irq in m.enabled) == (irq in m.pending) == remain and
                    u.mem_read(IPR+irq, 1)[0] == (128 if remain else 80), ('lifetime', n))
            require(not do('release', n, keys[n]) and not m.log, 'double release')
        require(not m.enabled and all(get(u, CCM+4*i) == 0 for i in range(5)), 'clock leak')
        last = keys
    return END-m.low


def ownership():
    m = Machine()
    do, u = m.invoke, m.u
    for pin, fast, mode in ((55, 0, 1), (FULL, 1, 2), (0, 2, 1), (1, 0, 7)):
        require(not do('claim', pin, fast, mode) and not m.log, 'invalid request')
    put(u, MUX_GATE, 0x10014)
    put(u, CCM+12, 0x1001)
    a = do('claim', 2, 0, 1)
    b = do('claim', 3, 0, 2)
    led = do('claim', 13, 1, 4)
    require(a and b and led and len({a, b, led}) == 3, 'ticket reuse')
    for foreign in (0, b, FULL):
        for op, pin, more, denied in [('get', 2, (), 2), ('put', 13, (2,), 0),
                                       ('listen', 2, (4, 128), 0), ('events', 2, (), FULL),
                                       ('unlisten', 2, (), 0), ('release', 2, (), 0)]:
            require(do(op, pin, foreign, *more) == denied and not m.log, ('wrong key', op))
    require(do('put', 13, led, 2) and not do('listen', 13, led, 4, 128), 'output')
    put(u, BASE[3]+8, 16)
    require(do('get', 2, a) == 1 and do('get', 3, b) == 0, 'input')
    for priority in (1, 127, 256, FULL):
        require(not do('listen', 2, a, 4, priority) and not m.log, 'invalid priority')
    for inherited in (m.enabled, m.pending):
        inherited.add(86)
        require(not do('listen', 2, a, 4, 128) and not m.log and 86 in inherited, 'foreign IRQ')
        inherited.clear()
    put(u, BASE[3]+20, 1)
    require(not do('listen', 2, a, 4, 128) and not m.log, 'foreign IMR')
    put(u, BASE[3]+20, 1 << 31)
    require(do('listen', 2, a, 0, 128), 'unrelated vector')
    require(not do('listen', 3, b, 4, 64) and not m.log, 'priority conflict')
    require(do('listen', 3, b, 4, 128) and all(addr < ISER for addr, _ in m.log), 'second user')
    port = m.port[BASE[3]]
    port.pending = FULL
    do(86)
    require(get(u, BASE[3]+20) == 0x80000020 and port.pending == FULL ^ 48, 'level masking')
    port.pending = FULL
    do(86)
    require(port.pending == FULL ^ 32 and do('events', 2, a) == 1 and
            do('events', 3, b) == 2, 'held level starved neighbor')
    require(do('unlisten', 2, a) and do('listen', 2, a, 1, 128), 'rearm')
    put(u, m.sym['slots']+16*2+12, FULL-1)
    port.pending = 16
    do(86)
    require(do('events', 2, a) == FULL-1, 'saturation')
    require(do('release', 2, a) and get(u, CCM+12) == 0x3001, 'premature gate release')
    put(u, CCM+12, 0x3011)
    require(do('release', 3, b) and get(u, CCM+12) == 0x1011 and
            get(u, MUX_GATE) == 0x1003c, 'shared clocks')
    require(do('release', 13, led) and get(u, MUX_GATE) == 0x10014, 'restore original gates')
    put(u, m.sym['last_ticket'], FULL-1)
    key = do('claim', 13, 0, 3)
    require(key == FULL and do('release', 13, key) and
            not do('claim', 13, 1, 3) and not m.log, 'ticket wrapped')


def failures():
    for bad in (MUX_GATE, CCM+12):
        m = Machine(True)
        hook = m.u.hook_add(UC_HOOK_MEM_READ, lambda u, *_: put(u, bad, 0), begin=bad, end=bad+3)
        require(not m.invoke('claim', 2, 0, 1) and get(m.u, MUX_GATE) == 0, 'failed gate')
        m.u.hook_del(hook)
        require(m.invoke('claim', 2, 0, 1) == 1 and m.invoke('release', 2, 1), 'retry')
    m = Machine(True)
    for offset in (4, 20):
        put(m.u, FAST[3]+offset, 16)
        require(not m.invoke('claim', 2, 0, 1) and get(m.u, FAST[3]+offset) == 16
                and not get(m.u, MUX_GATE), 'stolen alias')
        put(m.u, FAST[3]+offset, 0)
    key = m.invoke('claim', 2, 1, 1)
    require(key and m.invoke('listen', 2, key, 4, 128), 'claim after failure')
    put(m.u, MUX_GATE, 0)
    require(not m.invoke('release', 2, key) and not m.invoke('claim', 2, 0, 1)
            and 157 in m.enabled, 'lost ownership on partial shutdown')
    put(m.u, MUX_GATE, 60)
    require(m.invoke('release', 2, key) and not m.enabled, 'shutdown retry')


def interleave(steps):
    """Deterministic reference model for mixed ownership, switching and partial reads."""
    rng = random.Random(41062)
    m = Machine()
    do, u = m.invoke, m.u
    pins = {0: (0, 3), 1: (0, 2), 2: (3, 4), 3: (3, 5), 7: (1, 17), 13: (1, 3),
            14: (0, 18), 28: (2, 18), 42: (2, 15), 54: (3, 29)}
    owners, last, subscribed, counts = {}, {}, set(), {}
    def vector(pin):
        bank, bit = pins[pin]
        return 157 if owners[pin][1] else 80+bank*2+bit//16

    for i in range(steps):
        n = rng.choice(list(pins))
        if n not in owners:
            fast = rng.randrange(2)
            ticket = do('claim', n, fast, 1, masked=i%2)
            require(ticket and ticket != last.get(n), ('reclaim', i, n))
            owners[n] = ticket, fast
            counts[n] = 0
        else:
            ticket, fast = owners[n]
            op = rng.randrange(7)
            if op == 0:
                require(do('release', n, ticket), ('release', i))
                last[n] = ticket
                del owners[n]
                subscribed.discard(n)
            elif op == 1:
                require(do('listen', n, ticket, 4, 96) == int(n not in subscribed), 'subscribe')
                subscribed.add(n)
            elif op == 2:
                require(do('unlisten', n, ticket) == int(n in subscribed), 'unsubscribe')
                subscribed.discard(n)
                counts[n] = 0
            elif op == 3:
                require(do('events', n, ticket) == counts[n], ('consume', i))
                counts[n] = 0
            elif op == 4:
                require(do('events', n, last.get(n, 0)) == FULL, 'stale consumer')
                require(not do('claim', n, 1-fast, 0), 'contending bank')
            elif subscribed:
                irq = rng.choice(sorted(m.enabled))
                for pin in sorted(subscribed):
                    if vector(pin) == irq and rng.randrange(2):
                        bank, bit = pins[pin]
                        base = (FAST if owners[pin][1] else BASE)[bank]
                        m.port[base].pending |= 1 << bit
                        counts[pin] += 1
                do(irq)
        require(m.enabled == {vector(pin) for pin in subscribed}, ('vector set', i))
        for pin in owners:
            require(get(u, m.sym['slots']+16*pin+12) == counts[pin], ('bad delivery', i, pin))
    for n, (ticket, _) in owners.items():
        require(do('release', n, ticket), 'cleanup')
    require(not m.enabled and not any(get(u, CCM+4*i) for i in range(5)), 'teardown')


def late_arrival():
    # A second pin fires between the ISR read and its neighbor's W1C.
    m = Machine(True)
    keys = {n: m.invoke('claim', n, 1, 1) for n in (2, 3)}
    for n, key in keys.items():
        require(m.invoke('listen', n, key, 4, 64), 'arrival setup')
    base = FAST[3]
    port = m.port[base]
    port.pending = 16
    hook = m.u.hook_add(UC_HOOK_MEM_READ, lambda *_: setattr(port, 'pending', 48),
                        begin=base+20, end=base+23)
    m.invoke(157)
    m.u.hook_del(hook)
    require(port.pending == 32 and m.invoke('events', 2, keys[2]) == 1 and
            m.invoke('events', 3, keys[3]) == 0, 'late neighbor lost')
    m.invoke(157)
    require(not port.pending and m.invoke('events', 3, keys[3]) == 1, 'late event undelivered')


if __name__ == '__main__':
    result = boot()
    result['registers_checked'] = check_map()
    result['all_routes_stack_bytes'] = all_routes()
    ownership()
    failures()
    late_arrival()
    interleave(2048)
    result.update(interleaved_steps=2048, routes=110, vectors=IRQS, physical_validation=False)
    text = json.dumps(result, indent=2, sort_keys=True)+'\n'
    (OUT/'gpio_shared.json').write_text(text)
    print(text)
