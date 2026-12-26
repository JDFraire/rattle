# SPDX-License-Identifier: Apache-2.0
"""Compare entire IRQ 157 bodies. Synthetic exception entry and return."""
import json
import subprocess
from elftools.elf.elffile import ELFFile
from unicorn import UC_HOOK_CODE, UC_PROT_EXEC, UC_PROT_READ
from unicorn.arm_const import UC_ARM_REG_SP
from gpio_shared_test import Machine, END, FAST, OUT, get, require
from native import CROSS
from catalog import catalog
from pac import gpio


def profile(opt):
    m = Machine()
    if opt:
        elf = OUT/('irq_'+opt+'.elf')
        symbols = ['--defsym='+s+'='+str(m.sym[s]) for s in ('banks', 'slots', 'pin_numbers')]
        subprocess.run([CROSS+'ld', '-e', 'irq_control', '-Ttext=0x100000', *symbols,
                        OUT/('irq_'+opt+'.o'), '-o', elf], check=True)
        with elf.open('rb') as stream:
            linked = ELFFile(stream)
            text = linked.get_section_by_name('.text').data()
            m.sym['gpio_handler_test'] = linked['e_entry']
        m.u.mem_map(0x100000, 4096, UC_PROT_READ | UC_PROT_EXEC)
        m.u.mem_write(0x100000, text)
        size = len(text)
    else:
        size = m.sym['irq157_end'] - (m.sym['irq157'] & ~1)
    counts, stack, steps = {}, [], []
    def step(cpu, addr, width, _):
        steps.append(addr)
        stack.append(END-cpu.reg_read(UC_ARM_REG_SP))

    active = []
    # One unused GPIO bit per bank to detect accidental acknowledgements.
    unused = [1, 1 << 4, 1, 1]
    def add(n, bank, bit, trigger=4):
        owner = m.invoke('claim', n, 1, 1)
        require(owner and m.invoke('listen', n, owner, trigger, 128), n)
        active.append((n, bank, 1 << bit, trigger))
        return owner

    def measure(label, fire=True):
        writes = []
        for bank, base in enumerate(FAST):
            mask = sum(b for _, i, b, _ in active if i == bank and fire)
            levels = sum(b for _, i, b, t in active if i == bank and t < 2 and fire)
            if levels:
                writes.append((base+20, mask & ~levels))
            if mask:
                writes.append((base+24, mask))
            m.port[base].pending = unused[bank] | mask
        before = [get(m.u, m.sym['slots']+16*n+12) for n, *_ in active]
        hook = m.u.hook_add(UC_HOOK_CODE, step)
        steps.clear()
        m.invoke('handler_test' if opt else 157)
        m.u.hook_del(hook)
        counts[label] = len(steps)
        require(steps and m.log == writes and
                all(m.port[a].pending == unused[i] for i, a in enumerate(FAST)), (opt, label, m.log, writes))
        for prev, (n, *_) in zip(before, active):
            require(get(m.u, m.sym['slots']+16*n+12) == prev+int(fire), (label, n))

    measure('idle')
    add(2, 3, 4)
    measure('spurious', False)
    measure('one')
    add(3, 3, 5)
    measure('same_bank')
    add(0, 0, 3)
    add(13, 1, 3)
    add(28, 2, 18)
    measure('four_banks')
    key = add(1, 0, 2, 1)
    measure('with_level')
    require(m.invoke('unlisten', 1, key) and m.invoke('listen', 1, key, 4, 128), 'rearm')
    active[-1] = (1, 0, 4, 4)
    _, _, routes = catalog()
    for pin in sorted(set(range(55)) - {n for n, *_ in active}):
        channel = gpio(routes, pin, True)[2]
        add(pin, int(channel[4])-1, int(channel[-2:]))
    measure('all_55')
    return dict(instructions=counts, stack_bytes=max(stack), text_bytes=size)


if __name__ == '__main__':
    result = dict(manager=profile(None), controls={opt: profile(opt) for opt in ('O2','O3','Os')})
    manager = result['manager']
    for opt, ctrl in result['controls'].items():
        for key in ('stack_bytes', 'text_bytes'):
            require(manager[key] < ctrl[key], ('lost gain', opt, key))
        for case, count in ctrl['instructions'].items():
            require(manager['instructions'][case] < count, ('lost gain', opt, case))
    text = json.dumps(result, indent=2)+'\n'
    print(text)
    (OUT/'gpio_irq_compare.json').write_text(text)
