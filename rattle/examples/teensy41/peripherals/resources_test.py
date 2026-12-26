# SPDX-License-Identifier: Apache-2.0
"""Exercise linked owners, not just the Python planner. No physical claims."""
import json
import random
from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_MODE_MCLASS, UC_MODE_THUMB,
                     UC_PROT_EXEC, UC_PROT_READ)
from unicorn.arm_const import UC_ARM_REG_PC, UC_CPU_ARM_CORTEX_M7
from catalog import OUT, catalog
from gpio_shared_test import Machine, RAM, END, FLASH, CCM, MUX_GATE, FULL, get, put, require
from resources import Profile, board, inventory, overlaps, tables

# Independent oracle for the linked test plan. GPIO aliases share one key.
PINS = dict(uart={0, 1}, i2s={7, 8, 20, 21, 23}, enet=set(), spi={10, 11, 12, 13},
            i2c={18, 19}, adc_dma=set(), dma_pair=set(), dma_other=set(), dma_all=set(),
            uart_alt=set(), irq_a=set(), irq_b=set(), iomux=set(range(55)),
            bank={6, 7, 8, 9, 10, 11, 12, 13, 32, 34, 35, 36, 37})
EDGES = [('i2s', 'adc_dma'), ('i2s', 'dma_pair'), ('uart', 'uart_alt'),
         ('irq_a', 'irq_b'), ('bank', 'enet')]
EDGES += [('dma_all', p) for p in ('i2s', 'adc_dma', 'dma_pair', 'dma_other')]
EDGES += [('iomux', p) for p in ('uart', 'i2s', 'enet', 'spi', 'i2c')]


def conflict(a, b):
    if isinstance(a, int):
        return a == b if isinstance(b, int) else a in PINS[b]
    if isinstance(b, int):
        return b in PINS[a]
    return a == b or (a, b) in EDGES or (b, a) in EDGES


def op(m, key, action, *values, fast=0, masked=0):
    if isinstance(key, int):
        args = (fast, 1) if action == 'claim' else values
        return m.invoke(action, key, *args, masked=masked)
    return m.invoke('resource_'+action, m.sym['PROFILE_'+key], *values, masked=masked)


def pairs():
    m = Machine()
    total = denied = 0
    for a in PINS:
        for b in PINS:
            ticket = op(m, a, 'claim')
            require(ticket, a)
            other = op(m, b, 'claim', masked=1)
            require(bool(other) != conflict(a, b), (a, b, other))
            if other:
                require(not op(m, a, 'release', other) and not m.log, 'foreign release')
                require(op(m, b, 'release', other), 'release second')
            else:
                require(not m.log, 'conflict touched hardware')
                denied += 1
            require(op(m, a, 'valid', ticket) and op(m, a, 'release', ticket), a)
            require(not op(m, a, 'valid', ticket), 'stale')
            total += 1
    return total, denied


def pads():
    m = Machine()
    count = 0
    for p, pins in PINS.items():
        for n in sorted(pins):
            for fast in (0, 1):
                for first, second in [(p, n), (n, p)]:
                    key = op(m, first, 'claim', fast=fast)
                    require(key and not op(m, second, 'claim', fast=fast) and not m.log,
                            ('aliased pad', first, second, fast))
                    require(op(m, first, 'release', key), first)
                    count += 1
    return count


def mixed(steps):
    rng = random.Random(106241)
    m = Machine()
    keys = list(PINS)+list(range(55))
    held, last = {}, 0
    for i in range(steps):
        key = rng.choice(keys)
        if key in held and rng.randrange(3):
            valid = rng.randrange(4) != 0
            ticket = held[key] if valid else held[key]-1
            require(op(m, key, 'release', ticket, masked=i%2) == valid, ('drop', i, key))
            if valid:
                del held[key]
        else:
            ticket = op(m, key, 'claim', fast=rng.randrange(2), masked=i%2)
            blocked = any(conflict(key, other) for other in held)
            require(ticket == (0 if blocked else last+1), ('claim', i, key, held))
            if ticket:
                last = held[key] = ticket
        require(get(m.u, m.sym['last_ticket']) == last, 'epoch mismatch')
    for name, ticket in held.items():
        require(op(m, name, 'release', ticket), 'cleanup')
    require(not any(m.u.mem_read(CCM, 32)), 'leaked clock')
    return END-m.low


def faults():
    m = Machine()
    for bad in (m.sym['PROFILE_COUNT'], FULL):
        for action in ('claim', 'release', 'valid'):
            require(not m.invoke('resource_'+action, bad, 1) and not m.log, 'profile bounds')
    require(not op(m, 'uart', 'release', 0), 'zero key')
    require(op(m, 'uart', 'claim') == 1, 'first owner')
    # SAI1 and DMA are separate fields of CCGR5. Force the final gate low.
    reg = CCM+20
    put(m.u, reg, 0x80000000)
    hook = m.u.hook_add(UC_HOOK_MEM_READ, lambda u, *_: put(u, reg, get(u, reg) & ~0xc0000),
                        begin=reg, end=reg+3)
    require(not op(m, 'i2s', 'claim') and get(m.u, reg) == 0x80000000 and
            get(m.u, MUX_GATE) == 60 and op(m, 'uart', 'valid', 1), 'partial rollback')
    m.u.hook_del(hook)
    require(op(m, 'i2s', 'claim') == 2 and op(m, 'uart', 'release', 1), 'retry')
    require(get(m.u, MUX_GATE) == 60 and op(m, 'i2s', 'release', 2) and
            get(m.u, MUX_GATE) == 0 and get(m.u, reg) == 0x80000000, 'shared gate')
    put(m.u, m.sym['last_ticket'], FULL-1)
    require(op(m, 'uart', 'claim') == FULL and not op(m, 'i2c', 'claim') and
            not m.log and not op(m, 'uart', 'release', 1) and
            op(m, 'uart', 'release', FULL), 'stale or overflow')


def standalone(name, start, fail):
    with (OUT/(name+'.elf')).open('rb') as f:
        elf = ELFFile(f)
        entry = elf['e_entry']
        image = elf.get_section_by_name('.image').data()
        sym = {s.name:s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()}
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    u.mem_map(FLASH, (len(image)+4095) & ~4095, UC_PROT_EXEC | UC_PROT_READ)
    u.mem_write(FLASH, image)
    for page in (RAM, 0xe000e000, 0x400fc000):
        u.mem_map(page, 4096)
    size = sym['gpio_state_end']-RAM
    u.mem_write(RAM, b'\xa5'*size)
    if fail:
        u.hook_add(UC_HOOK_MEM_READ, lambda cpu, *_: put(cpu, MUX_GATE, 0),
                   begin=MUX_GATE, end=MUX_GATE+3)
    stop = sym['fault' if fail else start] & ~1
    u.emu_start(entry, stop, count=5000)
    require(u.reg_read(UC_ARM_REG_PC) == stop and get(u, sym['owners']) == int(not fail)
            and get(u, sym['last_ticket']) == int(not fail), ('standalone', name, fail))
    return size


def plans():
    regs, blocks, routes = args = catalog()
    all_blocks = [Profile('block'+str(i), (name,)) for i, name in enumerate(blocks)]
    tables(*args, all_blocks)
    for invalid in ([Profile('bad', ('UNKNOWN',))], [Profile('bad', (), dma=(32,))],
                    [Profile('bad', (), dma=(2,2))], [Profile('bad', (), irq=(160,))],
                    [Profile('bad', (), pads=('SD_B0_00',))], board()+board()):
        try:
            inventory(*args, invalid)
        except ValueError:
            continue
        raise AssertionError(invalid)
    # The same input selector on two different pads still conflicts.
    alt = Profile('alt', (), routes=('52:LPUART6_RX',))
    plan = inventory(*args, [board()[0], alt], True)
    require(overlaps(plan['uart'], plan['alt']), 'alternate route')
    plan = tables(*args, board(), external=['18:LPI2C1_SDA'])
    require('peers_4: .word external_owner, 0' in plan, 'unmanaged route conflict')
    return len(all_blocks)


if __name__ == '__main__':
    count, denied = pairs()
    faults()
    images = {}
    for name, first in [('uart','serial_init'), ('enet','board_init'),
                        ('i2s44100','pin13_output'), ('i2s48000','pin13_output')]:
        standalone(name, first, True)
        images[name] = standalone(name, first, False)
    steps = 4096
    result = dict(catalog_blocks=plans(), profiles=len(PINS), ordered_pairs=count,
                  denied_pairs=denied, pin_conflicts=pads(), mixed_steps=steps,
                  observed_stack_bytes=mixed(steps), standalone_state_bytes=images,
                  physical_validation=False)
    text = json.dumps(result, indent=2)+'\n'
    (OUT/'resources.json').write_text(text)
    print(text)
