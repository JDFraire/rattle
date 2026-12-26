# SPDX-License-Identifier: Apache-2.0
"""Run the linked Thumb code, injecting the millisecond tick and observing GPIO7."""
import hashlib
import json
import random
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_MEM_WRITE, UC_MODE_MCLASS, UC_MODE_THUMB
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_SP, UC_CPU_ARM_CORTEX_M7

from lower import lower

OUT = Path('out')
GPIO = 0x42004000
SET, CLEAR = GPIO + 0x84, GPIO + 0x88
STOP = 0x7fffc


def require(ok, message):
    if not ok:
        raise AssertionError(message)


def execute(name):
    u = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    for addr, size in [(0, 0x80000), (0x20000000, 0x80000), (GPIO, 4096),
                       (0x401f8000, 0x4000), (0x60000000, 0x10000)]:
        u.mem_map(addr, size)
    with (OUT / (name+'.elf')).open('rb') as stream:
        elf = ELFFile(stream)
        sym = {s.name: s for s in elf.get_section_by_name('.symtab').iter_symbols()}
        for sec in elf.iter_sections():
            if sec['sh_flags'] & 2 and sec['sh_type'] == 'SHT_PROGBITS' and sec.data_size:
                u.mem_write(sec['sh_addr'], sec.data())
    writes = []
    u.hook_add(UC_HOOK_MEM_WRITE, lambda uc, op, addr, size, val, ctx:
               writes.append((addr, size, val)), begin=GPIO, end=GPIO+4095)

    def call(fn, ms):
        u.mem_write(sym['systick_millis_count']['st_value'], (ms & 0xffffffff).to_bytes(4, 'little'))
        sp = sym['_estack']['st_value']
        u.reg_write(UC_ARM_REG_SP, sp)
        u.reg_write(UC_ARM_REG_LR, STOP | 1)
        writes.clear()
        u.emu_start(sym[fn]['st_value'] | 1, STOP, count=512)
        require(u.reg_read(UC_ARM_REG_PC) == STOP and u.reg_read(UC_ARM_REG_SP) == sp, fn)

    call('setup', 0)
    require(writes == [(GPIO+4, 4, 8), (CLEAR, 4, 8)], ('setup', writes))
    last = 0
    high = False
    edges = []
    ticks = list(range(10001)) + [0xffffff00, 0xffffffff, 243, 244, 244, 743, 744, 2250]
    rng = random.Random(41)
    for _ in range(10000):
        ticks.append((ticks[-1] + rng.choice([0, 1, 499, 500, 501, 3000])) & 0xffffffff)
    for t in ticks:
        call('loop', t)
        expected = []
        if (t-last) % (1 << 32) >= 500:
            last, high = t, not high
            edges.append(t)
            expected = [(SET if high else CLEAR, 4, 8)]
        require(writes == expected, (name, t, writes, expected))
    require(edges[:23] == list(range(500, 10001, 500)) + [0xffffff00, 244, 744], edges[:23])
    return dict(flash_image=sym['_flashimagelen']['st_value'],
                static_dtcm=sym['_ebss']['st_value']-0x20000000,
                static_ram2=sym['_heap_start']['st_value']-0x20200000,
                itcm_reserved=32768*sym['_itcm_block_count']['st_value'],
                setup=sym['setup']['st_size'], loop=sym['loop']['st_size'],
                calls=len(ticks), edges=len(edges),
                sha256=hashlib.sha256((OUT / (name+'.hex')).read_bytes()).hexdigest())


if __name__ == '__main__':
    mir = (OUT/'blink.rtm').read_bytes()
    for i in range(len(mir)):
        altered = bytearray(mir)
        altered[i] ^= 1
        try:
            lower(bytes(altered))
        except ValueError:
            continue
        raise AssertionError(f"accepted damaged MIR at byte {i}")
    result = {name: execute(name) for name in ('cpp', 'rattle')}
    result['identical_hex'] = (OUT/'cpp.hex').read_bytes() == (OUT/'rattle.hex').read_bytes()
    print(json.dumps(result, indent=2))
    (OUT/'test.json').write_text(json.dumps(result, indent=2)+'\n')
