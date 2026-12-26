# SPDX-License-Identifier: Apache-2.0
"""A narrow simulation of PHY management and software ownership of ENET descriptors."""
import struct
from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7
from catalog import OUT
from native import require


def phy_case(parse_hex, scenario):
    with (OUT/'enet.elf').open('rb') as f:
        elf = ELFFile(f)
        entry = elf['e_entry']
        image = parse_hex((OUT/'enet.hex').read_bytes(), entry)
        require(image == elf.get_section_by_name('.image').data(), 'ENET HEX')
        require(struct.unpack_from('<I',image,0x1004)[0] == entry, 'ENET IVT')
        failed = elf.get_section_by_name('.symtab').get_symbol_by_name('failed')[0]['st_value']
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(0x60000000, 16384, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_write(0x60000000, image)
    gpio, timer, mac, pll = 0x401bc000, 0x401ec000, 0x402d8000, 0x400d80e0
    for page in [0x2027f000, 0xe000e000, 0x400fc000, 0x400ac000, 0x401f8000, gpio, timer,
                 mac, pll & ~4095]:
        cpu.mem_map(page, 4096)
    commands, levels = [], []
    tick = 0

    def put(a, v):
        cpu.mem_write(a, struct.pack('<I',v))

    def read(u, op, a, size, v, ctx):
        nonlocal tick
        if a == timer:
            put(timer,0)
        elif a == timer+0x24:
            tick += 1
            put(a,tick)
        elif a == pll:
            put(a,0x80000000)
        elif a == mac+4:
            put(a,0x800000)
        elif a == mac+64:
            responses = {0x600a0000: 65535 if scenario == 'absent' else 0x2000,
                         0x600e0000: 0xa141, 0x505e0081: 0x81,
                         0x60060000: 4 if len(commands) == 5 else 0}
            put(a,responses[commands[-1]])

    def write(u, op, a, size, v, ctx):
        if a == mac+64:
            commands.append(v)
        if a in (gpio+0x84,gpio+0x88) and v == 8:
            levels.append(a == gpio+0x84)
            if len(levels) == 3:
                u.emu_stop()
        require(a != mac+0x14, 'diagnostic must not transmit')

    cpu.hook_add(UC_HOOK_MEM_READ, read, begin=0x40000000, end=0x40300000)
    cpu.hook_add(UC_HOOK_MEM_WRITE, write, begin=0x40000000, end=0x40300000)
    cpu.emu_start(entry, failed, count=500000)
    identify = [0x600a0000, 0x600e0000]
    if scenario == 'absent':
        from unicorn.arm_const import UC_ARM_REG_PC
        require(commands == identify and cpu.reg_read(UC_ARM_REG_PC) == failed, 'absent PHY')
    else:
        require(commands == identify+[0x505e0081]+[0x60060000]*4, commands)
        require(levels == [False,True,False], levels)
    return len(image)


def descriptors(run):
    ring, enet = 0x20270000, 0x402d8000
    cpu, call = run([OUT/'frames.o'], 'mac_start', {ring, enet})

    def word(a):
        return int.from_bytes(cpu.mem_read(a,4), 'little')

    call('mac_start',0x02000000,0x00010000,0)
    require(word(ring) == 0xa0000000 and word(ring+4) == ring+0x100, 'RX buffer')
    require(word(ring+68) == ring+0x800 and word(ring+64) == 0x20000000, 'TX buffer')
    require(word(enet+0x84) == 0x05ee4104 and word(enet+0x24) == 0x102, 'RMII')
    for n in (0,59,60,1514,1515,0xffffffff):
        cpu.mem_write(ring+64, struct.pack('<I',0x20000000))
        answer, events = call('tx_submit', n)
        stores = [(a,v) for op,a,_,v in events if op=='store']
        if 60 <= n <= 1514:
            require(answer == n and stores == [(ring+64,0xac000000|n),(enet+20,1<<24)], n)
            result, trace = call('tx_submit', n)
            require(result == 0 and not any(e[0]=='store' for e in trace), 'busy TX')
        else:
            require(not stores and answer == 0, 'bad length')
    for ctrl, expected in [(0x2800003f,0),(0x28000040,64),(0x280005ee,1518),(0x280005ef,0),
                           (0x28040040,0),(0x20000040,0),(0xa8000040,0)]:
        cpu.mem_write(ring,struct.pack('<I',ctrl))
        require(call('rx_size')[0] == expected, ctrl)
        stores = [e for e in call('rx_release')[1] if e[0]=='store']
        if ctrl & 0x80000000:
            require(not stores, 'DMA owns RX')
        else:
            require(word(ring) == 0xa0000000 and word(enet+16) == 1<<24, 'release')
