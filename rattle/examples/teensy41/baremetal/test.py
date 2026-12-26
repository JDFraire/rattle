# SPDX-License-Identifier: Apache-2.0
"""Check the actual HEX, then execute from its IVT entry with mocked MMIO."""
from pathlib import Path
import hashlib
import json
import random
import struct

from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import UC_ARM_REG_MSP, UC_CPU_ARM_CORTEX_M7

from thumb import emit

FLASH = 0x60000000
GPT = 0x401ec000
GPIO = 0x401bc000
OUT = Path('out')


def check(ok, detail):
    if not ok:
        raise AssertionError(detail)


def parse_hex(raw, entry):
    image = bytearray()
    upper = start = None
    eof = False
    for row in raw.splitlines():
        r = bytes.fromhex(row[1:].decode())
        count, addr, kind = struct.unpack('>BHB', r[:4])
        check(not eof and row.startswith(b':') and len(r) == count + 5
              and sum(r) % 256 == 0, row)
        value = int.from_bytes(r[4:-1], 'big')
        if kind == 4 and not addr and count == 2:
            upper = value << 16
        elif kind == 0 and upper == FLASH and addr == len(image):
            image.extend(r[4:-1])
        elif kind == 5 and not addr and count == 4 and start is None:
            start = value
        elif kind == 1 and not addr and not count:
            eof = True
        else:
            raise ValueError(row)
    check(eof and start == entry, 'missing EOF or wrong start address')
    return bytes(image)


def load():
    raw = (OUT/'blink.hex').read_bytes()
    with (OUT/'blink.elf').open('rb') as f:
        elf = ELFFile(f)
        entry = elf['e_entry']
        image = parse_hex(raw, entry)
        sections = {s.name: s for s in elf.iter_sections() if s['sh_flags'] & 2 and s.data_size}
        check(set(sections) == {'.image', '.stack'}, sections)
        check(image == sections['.image'].data(), 'HEX != ELF')
        stack = sections['.stack']
        check(stack['sh_type'] == 'SHT_NOBITS' and stack['sh_addr'] == 0x2027fc00
              and stack.data_size == 1024, 'stack')
        blink_size = elf.get_section_by_name('.symtab').get_symbol_by_name('blink')[0]['st_size']
    check(image[:4] == b'FCFB' and struct.unpack_from('<I', image, 0x50)[0] == 8388608,
          'FCB flash geometry')
    check(image[0x80:0x8a].hex() == 'eb04180aff1e04320126', 'quad-read LUT')
    check(struct.unpack_from('<11I', image, 4096) ==
          (0x432000d1, entry, 0, 0, 0x60001020, 0x60001000, 0, 0, FLASH, len(image), 0),
          'IVT or Boot Data')
    check(struct.unpack_from('<II', image, 0x1400) == (0x20280000, entry) and entry & 1,
          'vector table')
    return image, entry, dict(flash_image=len(image), stack_reservation=stack.data_size,
                              static_data=0, blink_code=blink_size,
                              sha256=hashlib.sha256(raw).hexdigest())


def execute(image, entry, rattle_io=False):
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    u.mem_map(FLASH, 8192, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_write(FLASH, image)
    for base in (0x2027f000, 0xe000e000, 0x400fc000, 0x400ac000, 0x401f8000, GPIO, GPT):
        u.mem_map(base, 4096)

    def put(addr, val):
        u.mem_write(addr, struct.pack('<I', val))

    # Nonzero neighbors catch destructive writes to shared registers.
    for addr in (0x400fc068, 0x400fc06c, 0x400fc078, 0x400ac06c, GPIO+4):
        put(addr, 0x10008 if addr == 0x400ac06c else 0x10000)
    writes = []
    ticks = list(range(10001)) + [0xffffff00, 0xffffffff, 243, 244, 244, 743, 744, 2250]
    rng = random.Random(41)
    for _ in range(10000):
        ticks.append((ticks[-1] + rng.choice([0, 1, 499, 500, 501, 3000])) & 0xffffffff)
    expected = [
        (0, 0xe000ed08, 0x60001400), (0, 0x400fc068, 0xc0010000),
        (0, 0x400fc06c, 0xf10000), (0, 0x400fc078, 0x1003c),
        (0, GPIO+0x88, 8), (0, GPIO+4, 0x10008), (0, 0x400ac06c, 0x10000),
        (0, 0x401f8338, 0x30), (0, 0x401f8148, 5), (0, GPT, 0),
        (0, GPT, 0x8000), (0, GPT, 0x742), (0, GPT+4, 0xb7cf), (0, GPT, 0x743)]
    if rattle_io:
        # pin13_output finishes before enabling GPT1.
        expected.insert(8, expected.pop(2))
    init = len(expected)
    last = high = 0
    for i, t in enumerate(ticks, 1):
        if (t-last) % (1 << 32) >= 500:
            last, high = t, 1-high
            expected.append((i, GPIO+(0x84 if high else 0x88), 8))
    calls = -1
    reset_reads = 0
    counter_sp = []

    def timer(cpu, op, addr, size, value, ctx):
        nonlocal calls, reset_reads
        if addr == GPT:
            reset_reads += 1
            if reset_reads == 3:
                put(GPT, 0)
        elif addr == GPT+0x24:
            counter_sp.append(cpu.reg_read(UC_ARM_REG_MSP))
            if calls == len(ticks):
                cpu.emu_stop()
                return
            calls += 1
            put(addr, ticks[calls-1] if calls else 0)

    def observe(cpu, op, addr, size, value, ctx):
        if rattle_io and 0x2027fc00 <= addr and addr+size <= 0x20280000:
            return
        event = (max(0, calls), addr, value)
        check(size == 4 and len(writes) < len(expected) and event == expected[len(writes)], event)
        writes.append(event)

    u.hook_add(UC_HOOK_MEM_READ, timer, begin=GPT, end=GPT+0xff)
    u.hook_add(UC_HOOK_MEM_WRITE, observe)
    u.emu_start(entry, 0, count=3000000 if rattle_io else 1000000)
    check(calls == len(ticks) and writes == expected and reset_reads == 3, 'incomplete trace')
    if rattle_io:
        check(len(set(counter_sp)) == 1 and 0x2027fc00 <= counter_sp[0] < 0x20280000,
              'stack drift in now_ms')
    else:
        check(u.reg_read(UC_ARM_REG_MSP) == 0x20280000, 'MSP')
    return dict(calls=calls, edges=len(writes)-init)


if __name__ == '__main__':
    mir = (OUT/'blink.rtm').read_bytes()
    for i in range(len(mir)):
        altered = bytearray(mir)
        altered[i] ^= 1
        try:
            emit(bytes(altered))
        except ValueError:
            continue
        raise AssertionError(f'accepted damaged MIR at byte {i}')
    image, entry, result = load()
    result.update(execute(image, entry))
    baseline = json.loads(Path('../results/test.json').read_text())['cpp']
    for key in ('calls', 'edges'):
        check(result[key] == baseline[key], key)
    print(json.dumps(result, indent=2))
    (OUT/'test.json').write_text(json.dumps(result, indent=2)+'\n')
