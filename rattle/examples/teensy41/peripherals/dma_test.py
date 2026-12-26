# SPDX-License-Identifier: Apache-2.0
"""Run the linked DMA firmware. Model byte commands and one software major loop."""

import hashlib
import json
import struct

from unicorn import (
    UC_HOOK_MEM_READ,
    UC_HOOK_MEM_WRITE,
    UC_MEM_WRITE,
    UC_PROT_EXEC,
    UC_PROT_READ,
)
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_PRIMASK,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
    UC_CPU_ARM_CORTEX_M7,
)

from test import (
    OUT,
    UC_ARCH_ARM,
    UC_MODE_MCLASS,
    UC_MODE_THUMB,
    ELFFile,
    Uc,
    blink,
    require,
)

# isort: split
# Import native-dependent generators after the local test module.
from catalog import catalog
from dma import check_map
from resources import Profile, inventory, overlaps

FLASH, RAM, END = 0x60000000, 0x2027F000, 0x20280000
BASE, TCD, MUX, BUF = 0x400E8000, 0x400E9000, 0x400EC000, 0x20250000
CCR, GATE = 0xE000ED14, 0x400FC07C
ERQ, ERR, INT, HRS = BASE + 12, BASE + 44, BASE + 36, BASE + 52
LAYOUT = "<IhHIiIhHiHH"


def read(u, address, size=4):
    return int.from_bytes(u.mem_read(address, size), "little")


def write(u, address, value, size=4):
    u.mem_write(address, value.to_bytes(size, "little"))


def command(u, address, size, n):
    require(size == 1 and n < 32, ("invalid command", address, n))
    bit = 1 << n
    if address in (BASE + 24, BASE + 25):
        eei = BASE + 20
        write(u, eei, read(u, eei) | bit if address == BASE + 25 else read(u, eei) & ~bit)
    elif address == BASE + 27:
        write(u, ERQ, read(u, ERQ) | bit)
    elif address == BASE + 28:
        csr = TCD + 32 * n + 28
        write(u, csr, read(u, csr, 2) & ~128, 2)
    elif address in (BASE + 26, BASE + 30, BASE + 31):
        reg = {BASE + 26: ERQ, BASE + 30: ERR, BASE + 31: INT}[address]
        write(u, reg, read(u, reg) & ~bit)
    else:
        raise AssertionError(("unmodeled DMA command", address))


class Device:
    def __init__(self, immediate=False, image_name="dma"):
        with (OUT / (image_name + ".elf")).open("rb") as f:
            e = ELFFile(f)
            self.entry = e["e_entry"]
            self.sym = {
                s.name: s["st_value"] for s in e.get_section_by_name(".symtab").iter_symbols()
            }
            image = e.get_section_by_name(".image").data()
            self.ram = e.get_section_by_name(".gpio_ram").data_size
        raw = (OUT / (image_name + ".hex")).read_bytes()
        require(blink.parse_hex(raw, self.entry) == image, "HEX and ELF differ")
        self.digest = hashlib.sha256(raw).hexdigest()
        self.size = len(image)
        u = self.u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
        u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
        u.mem_map(FLASH, (len(image) + 4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
        u.mem_write(FLASH, image)
        for page in [
            BASE,
            TCD,
            MUX,
            0x400FC000,
            0xE000E000,
            RAM,
            0x20260000,
            0x20258000,
            0x40084000,
            0x40384000,
            0x400C4000,
            0x40198000,
            0x403A0000,
        ]:
            u.mem_map(page, 4096)
        u.mem_map(BUF, 32768)
        self.low, self.writes, self.started = END, [], set()

        def hook(cpu, op, a, size, val, ctx):
            if END - 1024 <= a < END:
                self.low = min(self.low, a)
            if BASE <= a < MUX + 4096:
                require(cpu.reg_read(UC_ARM_REG_PRIMASK), "unprotected MMIO")
            if op != UC_MEM_WRITE or not BASE <= a < MUX + 4096:
                return
            self.writes.append((a, size, val))
            if a == BASE + 29:
                require(size == 1 and val < 32, "SSRT")
                self.started.add(val)
                write(cpu, TCD + 32 * val + 28, read(cpu, TCD + 32 * val + 28, 2) | 1, 2)
                if immediate:
                    self.transfer(val)
            elif a < TCD:
                command(cpu, a, size, val)
            elif a < MUX:
                require(size == (4 if a % 32 in (0, 8, 12, 16, 24) else 2), ("TCD width", a))
            else:
                require(
                    size == 4
                    and a < MUX + 128
                    and (not read(cpu, a) & (1 << 31) or (read(cpu, a) & 127) == (val & 127)),
                    "changed enabled mux",
                )

        u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, hook)

    def call(self, name, *args, masked=0):
        u = self.u
        self.writes.clear()
        for reg, value in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            u.reg_write(reg, value)
        u.reg_write(UC_ARM_REG_PRIMASK, masked)
        u.reg_write(UC_ARM_REG_SP, END)
        u.reg_write(UC_ARM_REG_LR, 0x80001)
        u.emu_start(self.sym[name] | 1, 0x80000, count=10000)
        require(
            u.reg_read(UC_ARM_REG_PC) == 0x80000
            and u.reg_read(UC_ARM_REG_SP) == END
            and u.reg_read(UC_ARM_REG_PRIMASK) == masked,
            (name, args, "ABI"),
        )
        return u.reg_read(UC_ARM_REG_R0)

    def transfer(self, n):
        require(n in self.started, "missing software request")
        self.started.remove(n)
        u, addr = self.u, TCD + 32 * n
        t = struct.unpack(LAYOUT, u.mem_read(addr, 32))
        size = t[3]
        src = BUF + n * 1024
        require(
            t == (src, 4, 514, size, 0, src + 512, 4, 1, 0, t[9], 1)
            and t[9] in (9, 11)
            and 0 < size <= 512
            and size % 4 == 0,
            ("bad TCD", t),
        )
        write(u, addr + 28, 72 | (t[9] & 2), 2)
        for i in range(0, size, 4):
            u.mem_write(t[5] + i, bytes(u.mem_read(t[0] + i, 4)))
        write(u, addr, src + size)
        write(u, addr + 16, src + 512 + size)
        write(u, addr + 28, 136 | (t[9] & 2), 2)
        if t[9] & 2:
            write(u, INT, read(u, INT) | (1 << n))


def copies():
    d = Device()
    op, u = d.call, d.u
    keys = [op("resource_claim", n) for n in range(32)]
    require(len(set(keys)) == 32 and min(keys) == 1, "32 owners")
    for n, k in enumerate(keys):
        src = BUF + 1024 * n
        require(
            op("dma_buffer", n, k, n, 0) == src and op("dma_buffer", n, k, n, 1) == src + 512,
            "arena",
        )
        u.mem_write(src, bytes((n + i) & 255 for i in range(512)) + b"\xa5" * 512)
        require(op("dma_start", n, k, n, 4 * (n + 1), masked=n % 2) == 1, ("start", n))
        require(
            not op("resource_release", n, k)
            and not op("dma_buffer", n, k, n, 1)
            and not op("dma_start", n, k, n, 4)
            and not d.writes,
            "early reuse",
        )
    for n in reversed(range(32)):
        k = keys[n]
        require(op("dma_poll", n, k, n) == 1, "START")
        d.transfer(n)
        require(op("dma_poll", n, k, n) == 2 and not op("resource_release", n, k), "DONE")
        require(op("dma_stop", n, k, n, masked=1) == 1, "stop")
        dst = op("dma_buffer", n, k, n, 1)
        size = 4 * (n + 1)
        require(
            u.mem_read(dst, size) == u.mem_read(dst - 512, size)
            and u.mem_read(dst + size, 512 - size) == b"\xa5" * (512 - size),
            "destination guard",
        )
        require(op("resource_release", n, k) and not op("dma_start", n, k, n, 4), "expired")
    require(not read(u, GATE), "gate leak")
    return END - d.low


def failures():
    d = Device()
    op, u = d.call, d.u
    key = op("resource_claim", 31)
    for args in [(31, key, 31, n) for n in (0, 1, 3, 5, 511, 513, 516, 0xFFFFFFFF)] + [
        (31, key, 32, 4),
        (31, key, 30, 4),
        (31, 0, 31, 4),
        (31, key + 1, 31, 4),
        (36, key, 31, 4),
        (41, key, 31, 4),
    ]:
        require(not op("dma_start", *args) and not d.writes, args)
    bit = 1 << 31
    for reg, v in [
        (CCR, 65536),
        (BASE, 32),
        (ERQ, bit),
        (ERR, bit),
        (HRS, bit),
        (INT, bit),
        (MUX + 31 * 4, 19),
        (BASE + 20, bit),
        (GATE, 0),
    ]:
        old = read(u, reg)
        write(u, reg, v)
        require(not op("dma_start", 31, key, 31, 512) and not d.writes, ("preflight", reg))
        write(u, reg, old)
    require(op("dma_start", 31, key, 31, 512) == 1, "restart")
    require(not op("dma_stop", 31, key + 1, 31) and not d.writes, "foreign cancel")
    require(op("dma_stop", 31, key, 31) == 4, "pending START")
    csr = TCD + 32 * 31 + 28
    write(u, csr, 64, 2)
    require(op("dma_stop", 31, key, 31) == 4 and not op("resource_release", 31, key), "active")
    write(u, csr, 0, 2)
    write(u, HRS, bit)
    require(op("dma_stop", 31, key, 31) == 4, "pending request")
    write(u, HRS, 0)
    write(u, ERR, bit | 2)
    write(u, INT, bit | 4)
    require(op("dma_poll", 31, key, 31) == 3, "channel error")
    require(
        op("dma_stop", 31, key, 31) == 3 and read(u, ERR) == 2 and read(u, INT) == 4,
        "selective clear",
    )
    require(op("resource_release", 31, key), "release")
    new = op("resource_claim", 31)
    require(
        new != key and not op("dma_start", 31, key, 31, 4) and op("dma_start", 31, new, 31, 4),
        "ABA",
    )
    d.transfer(31)
    require(
        op("dma_poll", 31, new, 31) == 2 and op("dma_stop", 31, new, 31) == 1,
        "ignore unrelated error",
    )


def routes():
    d = Device()
    op, u = d.call, d.u
    # Profile, channel, source, port, FIFO direction, beat bytes.
    configs = [
        (32, 0, 20, 0x40384022, False, 2),
        (32, 1, 19, 0x403840A2, True, 2),
        (33, 31, 24, 0x400C4024, True, 4),
        (34, 14, 70, 0x4019801C, False, 1),
        (34, 15, 71, 0x4019801C, True, 1),
        (35, 16, 80, 0x403A0064, False, 4),
        (35, 17, 79, 0x403A0074, True, 4),
    ]
    owners = {p: op("resource_claim", p) for p in range(32, 36)}
    for p, n, s, port, rx, beat in configs:
        k = owners[p]
        require(k and not op("resource_claim", n), "resource collision")
        require(not op("dma_buffer", p, k, n, int(not rx)), "FIFO pointer exposed")
        require(not op("dma_start", p, k, n, 256), "invalid major loop")
        for v in (s, 0x80000000 | s):
            write(u, MUX + 100, v)
            require(not op("dma_start", p, k, n, 512) and not d.writes, "duplicate SOURCE")
        write(u, MUX + 100, 0)
        require(op("dma_start", p, k, n, 512) == 1, ("route", n))
        t = struct.unpack(LAYOUT, u.mem_read(TCD + 32 * n, 32))
        require(
            t[0 if rx else 5] == port
            and t[3] == beat
            and t[7] == t[10] == 512 // beat
            and t[1] == (0 if rx else beat)
            and t[6] == (beat if rx else 0)
            and t[9] == (0 if s == 20 else 8),
            t,
        )
        require(d.writes[-2:] == [(MUX + n * 4, 4, 0x80000000 | s), (BASE + 27, 1, n)], "arm order")
    mask = sum(1 << n for _, n, *_ in configs)
    for p, n, *_ in configs:
        require(read(u, ERQ) == mask and not op("resource_release", p, owners[p]), "neighbor")
        require(op("dma_stop", p, owners[p], n) == 1 and not read(u, MUX + n * 4), "stop")
        mask &= ~(1 << n)
    for p, k in owners.items():
        require(op("resource_release", p, k), "release peripheral")
    return len(configs)


def interrupts():
    d = Device()
    op, u = d.call, d.u
    iser, ipr = 0xE000E100, 0xE000E400
    status = [0, 0]

    def nvic(cpu, mode, a, size, value, ctx):
        if a not in (iser, iser + 128, iser + 256, iser + 384):
            return
        index = (a - iser) // 256
        if mode == UC_MEM_WRITE:
            status[index] = status[index] & ~value if (a - iser) & 128 else status[index] | value
        else:
            write(cpu, a, status[index])

    u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, nvic, begin=iser, end=iser + 384)
    for vector in range(16):
        entry = read(u, FLASH + 0x1400 + 4 * (vector + 16))
        name = f"dma_irq{vector}"
        require(entry == d.sym[name] | 1, "wrong vector")
        write(u, ipr + vector, 32, 1)
        a, b = vector, vector + 16
        ka, kb = op("resource_claim", a), op("resource_claim", b)
        bit = 1 << vector
        for i in (0, 1):
            status[i] = bit
            require(not op("dma_listen", a, ka, a, 128) and status[i] == bit, "foreign vector")
            status[i] = 0
        require(not op("dma_listen", a, ka, a, 129), "invalid priority")
        require(op("dma_listen", a, ka, a, 128) and status[0] == bit | 65536, "first")
        require(
            not op("dma_listen", b, kb, b, 144) and read(u, ipr + vector, 1) == 128, "incompatible"
        )
        require(op("dma_listen", b, kb, b, 128, masked=1), "second")
        for n, key in [(a, ka), (b, kb)]:
            require(
                op("dma_start", n, key, n, 4) == 1 and not op("dma_unlisten", n, key, n),
                "in flight",
            )
            require(read(u, TCD + 32 * n + 28, 2) == 11, "INTMAJOR missing")
            d.transfer(n)
        other = 1 << ((a + 1) % 16)
        write(u, INT, (1 << a) | (1 << b) | other)
        op(name)
        require(
            read(u, INT) == other and d.writes == [(BASE + 31, 1, a), (BASE + 31, 1, b)],
            "selective IRQ",
        )
        write(u, INT, 0)
        require(not op("dma_events", b, ka, b), "foreign event")
        for n, key in [(a, ka), (b, kb)]:
            require(op("dma_events", n, key, n) and not op("dma_events", n, key, n), "latched bit")
            require(
                op("dma_stop", n, key, n) == 1 and not op("resource_release", n, key),
                "still subscribed",
            )
        require(op("dma_start", a, ka, a, 8) == 1, "rearm")
        d.transfer(a)
        op(name)
        require(op("dma_stop", a, ka, a) == 1 and not op("dma_events", a, ka, a), "stale interrupt")
        first, last = ((a, ka), (b, kb)) if vector % 2 else ((b, kb), (a, ka))
        n, key = first
        require(
            op("dma_unlisten", n, key, n)
            and op("resource_release", n, key)
            and status[0] == bit | 65536
            and read(u, ipr + vector, 1) == 128,
            "premature disable",
        )
        write(u, INT, 1 << n)
        op(name)
        require(not d.writes and read(u, INT) == 1 << n, "foreign interrupt")
        write(u, INT, 0)
        n, key = last
        status[1] = bit
        require(
            op("dma_unlisten", n, key, n)
            and op("resource_release", n, key)
            and status == [0, 0]
            and read(u, ipr + vector, 1) == 32,
            "restore vector",
        )


def failed_readback():
    d = Device()
    op, u = d.call, d.u
    k = op("resource_claim", 32)

    def drop(u, access, addr, size, value, ctx):
        write(u, addr, 0)

    hook = u.hook_add(UC_HOOK_MEM_READ, drop, begin=MUX, end=MUX + 3)
    require(op("dma_start", 32, k, 0, 512) == 4 and not op("resource_release", 32, k), "failed mux")
    u.hook_del(hook)
    require(op("dma_stop", 32, k, 0) == 1 and op("dma_start", 32, k, 0, 512) == 1, "retry")
    saved = read(u, GATE)
    write(u, GATE, 0)
    require(
        not op("dma_stop", 32, k, 0) and not d.writes and not op("resource_release", 32, k),
        "lost clock",
    )
    write(u, GATE, 192)
    require(
        op("dma_stop", 32, k, 0) == 4 and not op("resource_release", 32, k), "missing SAI clock"
    )
    write(u, GATE, saved)
    require(op("dma_stop", 32, k, 0) == 1 and op("resource_release", 32, k), "clock recovered")


if __name__ == "__main__":
    args = catalog()
    nregs = check_map(args[0])
    pair = inventory(
        *args,
        [
            Profile("a", ("SAI1",), dma=(0,), requests=("sai_rx",)),
            Profile("b", ("SAI1",), dma=(5,), requests=("sai_rx",)),
        ],
    )
    require("source:19" in pair["a"][0] and overlaps(*pair.values()), "source ownership")
    d = Device(True)
    d.u.mem_write(RAM, b"\xa5" * d.ram)
    stop = d.sym["dma_pass"] & ~1
    d.u.emu_start(d.entry, stop, count=30000)
    require(
        d.u.reg_read(UC_ARM_REG_PC) == stop
        and not read(d.u, d.sym["owners"])
        and not read(d.u, GATE),
        "copy diagnostic",
    )
    failures()
    interrupts()
    failed_readback()
    result = {
        "channels": 32,
        "completion_vectors": 16,
        "routes": routes(),
        "registers_checked": nregs,
        "image_bytes": d.size,
        "state_bytes": d.ram,
        "observed_stack_bytes": copies(),
        "hex_sha256": d.digest,
        "physical_validation": False,
    }
    text = json.dumps(result, indent=2) + "\n"
    (OUT / "dma.json").write_text(text)
    print(text)
