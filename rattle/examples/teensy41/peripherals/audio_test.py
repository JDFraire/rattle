# SPDX-License-Identifier: Apache-2.0
"""Exercise the two SAI1 images and check DMA configuration without a board."""
from fractions import Fraction
import struct
import json

from test import blink, run, require, OUT, ELFFile, Uc, UC_ARCH_ARM, UC_MODE_MCLASS, UC_MODE_THUMB
from dma_test import command, read, write, BASE, ERQ, ERR
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_PROT_READ, UC_PROT_EXEC
from unicorn.arm_const import UC_CPU_ARM_CORTEX_M7, UC_ARM_REG_PC

SAI = 0x40384000
PLL = 0x400d8070
CCM = 0x400fc000
DMA = 0x400e9000
MUX = 0x400ec000
PAGES = {SAI, PLL & ~4095, CCM, DMA, MUX, 0x400e8000, 0x401f8000, 0x400ac000, 0x401bc000}


def diagnostic(rate, case):
    path = OUT/f'i2s{rate}'
    with path.with_suffix('.elf').open('rb') as stream:
        elf = ELFFile(stream)
        entry = elf['e_entry']
        image = blink.parse_hex(path.with_suffix('.hex').read_bytes(), entry)
        require(elf.get_section_by_name('.image').data() == image, 'ELF/HEX mismatch')
        require(struct.unpack_from('<I', image, 0x1004)[0] == entry, 'IVT')
        stop = elf.get_section_by_name('.symtab').get_symbol_by_name('fault')[0]['st_value'] & ~1
    cpu = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    cpu.mem_map(0x60000000, 16384, UC_PROT_READ | UC_PROT_EXEC)
    cpu.mem_write(0x60000000, image)
    for page in PAGES | {0x20260000, 0x2027f000, 0xe000e000}:
        cpu.mem_map(page,4096)
    on, armed = [], []
    def owned(cpu, op, addr, size, val, ctx):
        require(armed and not read(cpu, ERQ) and not word(MUX) and not word(MUX+4)
                and not read(cpu,DMA+60,2) & 0xc1, 'CPU read before RX release')
    cpu.hook_add(UC_HOOK_MEM_READ,owned,begin=0x20260200,end=0x202603ff)
    def word(addr):
        return int.from_bytes(cpu.mem_read(addr,4),'little')

    def simulate(u, op, addr, size, val, ctx):
        if BASE <= addr < DMA:
            command(u,addr,size,val)
        elif addr==SAI+8 and val==0 and armed and case=='late_error':
            write(u,ERR,1)
        elif addr == PLL+8 and val == 0x1000:
            u.mem_write(PLL,struct.pack('<I',word(PLL) | 0x80000000))
        elif addr == 0x401bc084:
            on.append(val)
        elif addr == SAI+0x88 and val == 0x90000001:
            armed.append(1)
            require(word(ERQ)==3 and word(SAI+8)==0x90000001,'enable sequence')
            # Inspect the programmed TCDs before synthesizing one DMA block.
            tx, rx = [struct.unpack('<IhHIiIhHiHH',u.mem_read(a,32)) for a in [DMA,DMA+32]]
            require(tx == (0x20260000,2,257,2,-512,SAI+34,0,256,0,0,256),tx)
            require(rx == (SAI+162,0,257,2,0,0x20260200,2,256,0,8,256),rx)
            require(word(MUX) == 0x80000014 and word(MUX+4) == 0x80000013, 'DMA request')
            buf = bytes(u.mem_read(tx[0],512))
            require(buf == struct.pack('<HH',0x1357,0x2468)*128, 'channel order')
            if case == 'swap':
                buf = buf[2:]+buf[:2]
            if case == 'error':
                u.mem_write(0x400e802c,b'\x02')
            if case == 'unrelated':
                write(u, ERR, 8)
            u.mem_write(rx[5],buf)
            # DREQ disarms RX at the major boundary, TX keeps circulating.
            write(u,ERQ,1)
            write(u,DMA+60,0x88,2)

    cpu.hook_add(UC_HOOK_MEM_WRITE, simulate, begin=0x40000000,end=0x4038ffff)
    cpu.emu_start(entry,stop,count=40000)
    require(on == ([8] if case in ('connected','unrelated') else []), (rate,case,on))
    require(armed==[1] and not word(MUX) and not word(MUX+4) and not word(ERQ)
            and word(ERR)==(8 if case=='unrelated' else 0),'DMA not drained')
    require(cpu.reg_read(UC_ARM_REG_PC) == stop, 'did not finish')
    for addr, value in [(0x401f8180,3),(0x401f817c,3),(0x401f8124,3),(0x401f8128,3),
                        (0x401f8120,3),(0x401f8594,2),(0x401f8590,1),(0x401f85a4,1),
                        (SAI+0x18,0x10011f1b),(SAI+0x98,0x11f1b),(SAI+0x1c,0x1f1f1f00),
                        (SAI+0x9c,0x1f1f1f00),(SAI+0x10,0x47000001),(SAI+0x90,0x07000001),
                        (SAI+8,0),(SAI+0x88,0)]:
        require(word(addr)==value, hex(addr))
    require((word(CCM+0x1c)>>10)&3 == 2, 'PLL4 source')
    mult = (word(PLL)&127) + Fraction(word(PLL+16),word(PLL+32))
    div = word(CCM+0x28)
    mclk = 24000000*mult/(((div>>6)&7)+1)/((div&63)+1)
    bclk = mclk/2/((word(SAI+0x90)&255)+1)
    require(mclk == 256*rate and bclk == 64*rate, 'clock equation')
    return dict(rate=rate, mclk=int(mclk), bclk=int(bclk), image=len(image))


if __name__ == '__main__':
    _, call = run([OUT/'i2s.o'], 'i2s_pll', PAGES)
    for bad in (0,8000,44099,44101,47999,48001,0xffffffff):
        require(call('i2s_pll',bad)==(0,[]) and call('i2s_root',bad)==(0,[]),bad)
    results = []
    for rate in (44100,48000):
        results.append(diagnostic(rate,'connected'))
        diagnostic(rate,'swap')
        diagnostic(rate,'error')
        diagnostic(rate,'unrelated')
        diagnostic(rate,'late_error')
    (OUT/'audio.json').write_text(json.dumps(results,indent=2)+'\n')
    print(results)
