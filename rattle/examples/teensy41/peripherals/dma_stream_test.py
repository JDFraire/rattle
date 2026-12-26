# SPDX-License-Identifier: Apache-2.0
"""Separate CPU and DMA views, with visibility only through SCB maintenance."""

import json
import struct

from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK

from dma_test import (
    BASE,
    BUF,
    CCR,
    END,
    ERQ,
    ERR,
    FLASH,
    INT,
    LAYOUT,
    MUX,
    OUT,
    TCD,
    UC_ARCH_ARM,
    UC_CPU_ARM_CORTEX_M7,
    UC_MODE_MCLASS,
    UC_MODE_THUMB,
    Device,
    ELFFile,
    Uc,
    blink,
    command,
    read,
    require,
    write,
)

SG, PIT, EEI = 0x20258000, 0x40084000, BASE + 20
INVALIDATE, CLEAN, BOTH = 0xE000EF5C, 0xE000EF68, 0xE000EF70


class Memory:
    def __init__(self, u, cached):
        self.cpu, self.cached, self.lines, self.trace = u, cached, {}, []
        write(u, CCR, int(cached) << 16)
        write(u, 0xE000ED7C, 3 << 16)

        def maintain(cpu, op, reg, size, addr, ctx):
            if reg == 0xE000EF60 and not read(cpu, CCR) & 65536:
                return  # DCISW is checked independently by cache_boot.
            require(
                cached
                and size == 4
                and reg in (INVALIDATE, CLEAN, BOTH)
                and addr % 32 == 0
                and cpu.reg_read(UC_ARM_REG_PRIMASK)
                and (BUF <= addr < SG + 2048 or 0x20260000 <= addr < 0x20260400),
                ("invalid maintenance", hex(reg), hex(addr)),
            )
            self.trace.append((reg, addr))
            if reg in (CLEAN, BOTH):
                self.lines[addr] = bytes(cpu.mem_read(addr, 32))
            if reg == INVALIDATE:
                cpu.mem_write(addr, self.lines[addr])

        u.hook_add(UC_HOOK_MEM_WRITE, maintain, begin=INVALIDATE, end=BOTH)

    def load(self, addr, size):
        if not self.cached:
            return bytes(self.cpu.mem_read(addr, size))
        return b"".join(self.lines[a] for a in range(addr, addr + size, 32))[:size]

    def store(self, addr, data):
        if not self.cached:
            self.cpu.mem_write(addr, data)
            return
        for off in range(0, len(data), 32):
            chunk = data[off : off + 32]
            self.lines[addr + off] = chunk + self.lines[addr + off][len(chunk) :]


def retire(memory, n, payload=None):
    u, base = memory.cpu, TCD + n * 32
    t = struct.unpack(LAYOUT, u.mem_read(base, 32))
    a, so, attr, beat, slast, b, do, count, link, csr, total = t
    require(
        read(u, ERQ) & (1 << n)
        and slast == 0
        and count == total == 256 // beat
        and attr == {1: 0, 2: 257, 4: 514}[beat]
        and (so, do) in ((beat, 0), (0, beat)),
        t,
    )
    if do:
        require(len(payload) == 256, "RX payload")
        memory.store(b, payload)
    else:
        payload = memory.load(a, 256)
    if csr & 2:
        write(u, INT, read(u, INT) | (1 << n))
    if csr & 16:
        require(link == SG + n * 64 + (0 if csr & 256 else 32) and not csr & 8, "bad ESG link")
        u.mem_write(base, memory.load(link, 32))
    else:
        require(csr & 8 and link == 0, "unterminated descriptor")
        write(u, ERQ, read(u, ERQ) & ~(1 << n))
        write(u, base + 28, csr | 128, 2)
    return payload


def streams():
    blocks = 0
    for cached in (False, True):
        d = Device()
        u, op = d.u, d.call
        m = Memory(u, cached)
        for p, n, rx in [
            (32, 0, False),
            (32, 1, True),
            (33, 31, True),
            (34, 14, False),
            (34, 15, True),
            (35, 16, False),
            (35, 17, True),
        ]:
            k = op("resource_claim", p)
            args = (p, k, n)
            start = op("dma_buffer", *args, int(rx))
            u.mem_write(start, b"\x00" * 256 + b"\x01" * 256)
            require(not op("dma_stream", p, k + 1, n), "foreign stream")
            require(op("dma_stream", *args) == 1, "stream")
            require(not op("dma_take", *args) and not op("dma_buffer", *args, int(rx)), "early")
            for i in range(64):
                expected = bytes([i]) * 256
                require(retire(m, n, expected) == expected, ("wire", n, i))
                bank = start + 256 * (i % 2)
                require(not op("dma_take", p, 0, n), "foreign take")
                m.trace.clear()
                got = op("dma_take", *args, masked=i % 2)
                require(got == bank and not op("dma_take", *args), ("wrong bank", n, i, hex(got)))
                if rx:
                    require(bytes(u.mem_read(bank, 256)) == expected, "stale receive")
                else:
                    u.mem_write(bank, bytes([i + 2]) * 256)
                require(
                    not op("dma_submit", *args, bank ^ 256)
                    and not op("dma_submit", p, k + 1, n, bank),
                    "foreign bank",
                )
                require(
                    op("dma_submit", *args, bank) == 1 and not op("dma_submit", *args, bank),
                    "double submit",
                )
                ops = ([INVALIDATE, BOTH] if rx else [CLEAN]) if cached else []
                require(
                    m.trace == [(cmd, a) for cmd in ops for a in range(bank, bank + 256, 32)],
                    "cache overlap",
                )
                blocks += 1
            retire(m, n, bytes(256))
            borrowed = op("dma_take", *args)
            before = bytes(u.mem_read(borrowed, 256))
            retire(m, n, bytes([45]) * 256)
            require(
                borrowed
                and bytes(u.mem_read(borrowed, 256)) == before
                and op("dma_poll", *args) == 2
                and op("dma_submit", *args, borrowed) == 4
                and not op("resource_release", p, k),
                "missed deadline",
            )
            require(op("dma_stop", *args) == 1 and op("resource_release", p, k), "stream close")
    return blocks


def cached_copies():
    d = Device()
    op, u = d.call, d.u
    m = Memory(u, True)
    for n in range(32):
        key = op("resource_claim", n)
        args = n, key, n
        a = BUF + n * 1024
        require(not op("dma_stream", *args), "memory stream")
        for size in range(4, 513, 4):
            data = bytes([(size + n) % 256]) * 512
            u.mem_write(a, data + b"\xac" * 512)
            m.trace.clear()
            require(op("dma_start", *args, size) == 1, "cache start")
            m.store(a + 512, m.load(a, size))
            write(u, TCD + n * 32 + 28, 136, 2)
            if size == 4:
                write(u, CCR, 0)
                require(
                    not op("dma_stop", *args) and not op("resource_release", n, key),
                    "cache mode changed",
                )
                write(u, CCR, 65536)
            require(op("dma_stop", *args) == 1, "cache stop")
            require(
                bytes(u.mem_read(a + 512, 512)) == data[:size] + b"\xac" * (512 - size),
                "partial cache line",
            )
            require(
                m.trace
                == [
                    (reg, b + i)
                    for reg, b in [(CLEAN, a), (BOTH, a + 512), (INVALIDATE, a + 512)]
                    for i in range(0, size, 32)
                ],
                "cache coverage",
            )
        require(op("resource_release", n, key), "copy close")
    return 32 * 128


def errors():
    d = Device()
    op, u = d.call, d.u
    m = Memory(u, True)
    require(read(u, FLASH + 0x1400 + 32 * 4) == d.sym["dma_error_irq"] | 1, "IRQ16")
    p = 32
    k = op("resource_claim", p)
    for reg, value in ((EEI, 8), (0xE000E100, 65536), (0xE000E200, 65536)):
        write(u, reg, value)
        require(not op("dma_listen", p, k, 0, 64), "error vector conflict")
        write(u, reg, 0)
    for n in (0, 1):
        require(op("dma_listen", p, k, n, 64) and op("dma_stream", p, k, n) == 1, "subscribe")
        retire(m, n, bytes(256))
        op("dma_irq" + str(n))
        require(op("dma_events", p, k, n) == 1, "completion")
    require(read(u, EEI) == 3, "SEEI")
    write(u, ERR, 11)
    op("dma_error_irq")
    require(
        read(u, ERR) == 11
        and read(u, EEI) == 0
        and d.writes == [(BASE + 24, 1, 0), (BASE + 24, 1, 1)],
        "error isolation",
    )
    write(u, ERR, 8)
    for n in (1, 0):
        args = p, k, n
        require(
            op("dma_events", *args) == 1
            and not op("dma_events", *args)
            and op("dma_poll", *args) == 3
            and not op("dma_take", *args),
            "sticky",
        )
        require(op("dma_stop", *args) == 3 and op("dma_unlisten", *args), "error cleanup")
    require(read(u, ERR) == 8 and op("resource_release", p, k), "foreign error")


def linked():
    d = Device()
    op, u = d.call, d.u
    k = op("resource_claim", 36)
    a, b = (36, k, 2), (36, k, 3)
    require(k and not op("resource_claim", 2) and not op("resource_claim", 3), "pair lease")
    require(not op("dma_start", *a, 512) and not d.writes, "unarmed target")
    for n in [3, 2]:
        u.mem_write(BUF + n * 1024, bytes([n]) * 512)
        require(op("dma_start", 36, k, n, 512) == 1, "pair")
    require(d.started == {2} and op("dma_stop", *b) == 4, "premature target release")
    for n in [2, 3]:
        addr = TCD + n * 32
        t = struct.unpack(LAYOUT, u.mem_read(addr, 32))
        require(t[9] == (0x329 if n == 2 else 9) and t[3] == 512, t)
        u.mem_write(t[5], bytes(u.mem_read(t[0], 512)))
        write(u, addr + 28, t[9] & ~1 | 128, 2)
        if t[9] & 32:
            target = TCD + 32 * ((t[9] >> 8) & 31) + 28
            write(u, target, read(u, target, 2) | 1, 2)
        require(op("dma_poll", 36, k, n) == 2 and read(u, t[5], 1) == n, "linked data")
    require(
        op("dma_stop", *a) == 1
        and not op("dma_start", *a, 512)
        and op("dma_stop", *b) == 1
        and op("resource_release", 36, k),
        "repeat link",
    )


def timers():
    for n in range(4):
        d = Device()
        op, u = d.call, d.u
        k = op("resource_claim", 37 + n)
        args = 37 + n, k, n
        timer = PIT + 0x100 + 16 * n
        write(u, PIT, 3)
        write(u, timer, 71)
        write(u, timer + 8, 1)
        require(
            k and not op("resource_claim", 37 + (n + 1) % 4) and not op("dma_start", *args, 512),
            "timer conflict",
        )
        write(u, timer + 8, 0)
        require(not op("dma_start", *args, 4) and op("dma_start", *args, 512) == 1, "timer arm")
        require(
            read(u, MUX + n * 4) == 0xE0000000
            and read(u, ERQ) == 1 << n
            and read(u, timer) == 23999
            and read(u, timer + 8) == 1
            and read(u, PIT) == 1,
            "timer setup",
        )
        t = struct.unpack(LAYOUT, u.mem_read(TCD + n * 32, 32))
        require(t[1:5] == (4, 514, 4, 0) and t[6:] == (4, 128, 0, 8, 128), t)
        for tick in range(t[7]):
            write(u, t[0] + tick * 4, tick + 1)
            write(u, t[5] + tick * 4, read(u, t[0] + tick * 4))
        write(u, TCD + n * 32 + 28, 136, 2)
        write(u, ERQ, 0)
        require(
            op("dma_poll", *args) == 2
            and op("dma_stop", *args) == 1
            and read(u, t[5] + 508) == 128
            and read(u, timer) == 71
            and not read(u, timer + 8)
            and read(u, PIT) == 3
            and op("resource_release", 37 + n, k),
            "timer restoration",
        )


def audio(rate, cached, case):
    from audio_test import PAGES, PLL, SAI

    path = OUT / f"stream{rate}"
    with path.with_suffix(".elf").open("rb") as stream:
        elf = ELFFile(stream)
        entry = elf["e_entry"]
        sym = {s.name: s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()}
        image = blink.parse_hex(path.with_suffix(".hex").read_bytes(), entry)
        require(image == elf.get_section_by_name(".image").data(), "image")
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    u.mem_map(FLASH, (len(image) + 4095) & ~4095)
    u.mem_write(FLASH, image)
    for a in PAGES | {SG, 0x20260000, END - 4096, 0xE000E000}:
        u.mem_map(a, 4096)
    m = Memory(u, cached)
    led, blocks, frames = [], [], []

    def mmio(cpu, access, a, size, value, ctx):
        if BASE <= a < TCD:
            command(cpu, a, size, value)
        elif a == PLL + 8 and value == 4096:
            write(cpu, PLL, read(cpu, PLL) | 0x80000000)
        elif a == 0x401BC084:
            led.append(value)
        elif a == SAI + 8 and not value and blocks and case == "late_error":
            write(cpu, ERR, 2)

    def tick(cpu, *args):
        require(
            read(cpu, ERQ) == 3 and read(cpu, SAI + 8) == read(cpu, SAI + 0x88) == 0x90000001,
            "audio requests",
        )
        wire = retire(m, 0)
        require(wire == struct.pack("<HH", 0x1357, 0x2468) * 64, "PCM")
        if case == "swap" and len(blocks) == 3:
            wire = wire[2:] + wire[:2]
        retire(m, 1, wire)
        blocks.append(1)
        if case == "late" and len(blocks) == 4:
            retire(m, 1, wire)
        if case == "error" and len(blocks) == 4:
            write(cpu, ERR, 1)

    def inspect(cpu, op, a, size, value, ctx):
        bank = (a - 0x20260200) // 256
        require(
            read(cpu, sym["dma_banks"] + 1, 1) == 3 + bank
            and read(cpu, TCD + 32 + 16) != 0x20260200 + 256 * bank
            and size == 4,
            "CPU/DMA overlap",
        )
        frames.append(a)

    u.hook_add(UC_HOOK_MEM_WRITE, mmio, begin=0x40000000, end=0x4038FFFF)
    u.hook_add(UC_HOOK_MEM_READ, inspect, begin=0x20260200, end=0x202603FF)
    pc = sym["stream_service"] & ~1
    u.hook_add(UC_HOOK_CODE, tick, begin=pc, end=pc)
    stop = sym["fault"] & ~1
    u.emu_start(entry, stop, count=500000)
    require(
        u.reg_read(UC_ARM_REG_PC) == stop
        and not read(u, ERQ)
        and not read(u, MUX)
        and not read(u, MUX + 4)
        and not read(u, ERR)
        and not read(u, sym["dma_busy"])
        and led == ([8] if case == "ok" else []),
        (rate, cached, case, len(blocks), len(frames), led),
    )
    if case in ("ok", "late_error"):
        require(len(blocks) == 32 and len(frames) == 2048, "stream count")
    else:
        require(len(blocks) == 4, "fault injection")
    return len(image)


def cache_boot():
    for enabled, valid in ((False, True), (True, True), (False, False)):
        d = Device(True, "dma_cached")
        u = d.u
        m = Memory(u, True)
        write(u, CCR, 65536 if enabled else 0)
        write(u, 0xE000ED80, ((255 if valid else 127) << 13) | (3 << 3) | 1)
        indices = []

        def sets(cpu, op, a, size, value, ctx, indices=indices):
            require(not read(cpu, CCR) & 65536 and size == 4, "cache already enabled")
            indices.append(value)

        def transfer(cpu, op, a, size, value, ctx, m=m):
            require(read(cpu, CCR) & 65536, "cache still off")
            m.store(BUF + 512, m.load(BUF, 512))

        u.hook_add(UC_HOOK_MEM_WRITE, sets, begin=0xE000EF60, end=0xE000EF60)
        u.hook_add(UC_HOOK_MEM_WRITE, transfer, begin=BASE + 29, end=BASE + 29)
        stop = d.sym["dma_pass" if valid else "fault"] & ~1
        u.emu_start(d.entry, stop, count=60000)
        require(u.reg_read(UC_ARM_REG_PC) == stop and bool(m.trace) == valid, "cache startup")
        expected = [i << 5 | j << 30 for i in range(255, -1, -1) for j in range(3, -1, -1)]
        require(indices == (expected if valid and not enabled else []), "cache sets and ways")
    return d.size


def request_gates():
    for p, n, reg, bit, other in [
        (33, 31, 0x400C4048, 2, 64),
        (34, 14, 0x40198010, 1 << 23, 1 << 21),
        (34, 15, 0x40198010, 1 << 21, 1 << 23),
        (35, 16, 0x403A001C, 1, 2),
        (35, 17, 0x403A001C, 2, 1),
    ]:
        d = Device()
        u, op = d.u, d.call
        args = p, op("resource_claim", p), n
        write(u, reg, bit | other)
        require(not op("dma_start", *args, 512) and not d.writes, "busy FIFO")
        write(u, reg, other)

        def check(cpu, op, a, size, value, ctx, n=n):
            require(
                size == 4 and read(cpu, ERQ) & (1 << n) and read(cpu, MUX + 4 * n) & (1 << 31),
                "gate order",
            )

        u.hook_add(UC_HOOK_MEM_WRITE, check, begin=reg, end=reg)
        require(op("dma_stream", *args) == 1 and read(u, reg) == bit | other, "FIFO enable")
        write(u, BASE + 52, 1 << n)
        require(
            op("dma_stop", *args) == 4
            and read(u, reg) == other
            and read(u, ERQ) & (1 << n)
            and not op("resource_release", p, args[1]),
            "pending FIFO",
        )
        write(u, BASE + 52, 0)
        require(
            op("dma_stop", *args) == 1
            and read(u, reg) == other
            and op("resource_release", p, args[1]),
            "FIFO stop",
        )


def race():
    # Model both outcomes at the CSR write. A retiring terminal TCD blocks
    # ESG. A successful fetch can replace the CSR before its readback.
    for won in (False, True):
        d = Device()
        u, op = d.u, d.call
        m = Memory(u, True)
        args = 32, op("resource_claim", 32), 1
        require(op("dma_stream", *args) == 1, "race setup")
        retire(m, 1, bytes(256))
        bank = op("dma_take", *args)
        csr = TCD + 60
        state = []

        def change(cpu, mode, a, size, value, ctx, state=state, won=won, m=m, csr=csr):
            if mode == UC_MEM_WRITE:
                state.append(1)
            elif state == [1]:
                if won:
                    retire(m, 1, bytes(256))
                else:
                    write(cpu, ERQ, 0)
                    write(cpu, csr, 0x188, 2)
                state.append(2)

        u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, change, begin=csr, end=csr + 1)
        require(op("dma_submit", *args, bank) == (1 if won else 4) and state == [1, 2], "ESG race")
        require(op("dma_take", *args) == (bank + 256 if won else 0), "wrong bank after race")
        require(op("dma_stop", *args) == 1, "race stop")


if __name__ == "__main__":
    race()
    request_gates()
    errors()
    linked()
    timers()
    images = {}
    for rate in (44100, 48000):
        for cached in (False, True):
            for case in ("ok", "swap", "late", "error", "late_error"):
                images[rate] = audio(rate, cached, case)
    result = {
        "cached_image_bytes": cache_boot(),
        "cached_copies": cached_copies(),
        "stream_handoffs": streams(),
        "stream_routes": 7,
        "bank_bytes": 256,
        "pit_channels": 4,
        "major_link": [2, 3],
        "error_vector": 16,
        "stream_images": images,
        "frames_per_success": 2048,
        "physical_validation": False,
    }
    text = json.dumps(result, indent=2) + "\n"
    (OUT / "dma_stream.json").write_text(text)
    print(text)
