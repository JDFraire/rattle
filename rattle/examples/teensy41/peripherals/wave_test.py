# SPDX-License-Identifier: Apache-2.0
"""Run linked Thumb. Register semantics are injected, not a model of elapsed time."""

import json
import struct

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK

from dma_test import (
    BUF,
    END,
    ERQ,
    ERR,
    FLASH,
    HRS,
    LAYOUT,
    MUX,
    OUT,
    RAM,
    TCD,
    Device,
    read,
    require,
    write,
)

# isort: split
from resources import board, inventory, overlaps
from timers import QT_PADS
from timers import plans as timer_plans
from wave_gen import DESTS, PINS, PWM, SHARED, VECTORS, XB, audit, catalog, plans

XF = 161
ISER, IPR = 0xE000E100, 0xE000E400
CLOCK = 0x400FC078
IRQS = [116, 117] + [v + i for v in VECTORS for i in range(5)]


class Board(Device):
    def __init__(self, tag="wave", auto=False):
        super().__init__(image_name=tag)
        u = self.u
        self.desc = json.loads(
            (OUT / ("wave_all.json" if tag == "wave_all" else "wave.json")).read_text()
        )
        self.trace = []
        self.auto = auto
        self.deferred = {}
        self.ignore = None
        self.nvic = {}
        self.live = {}
        self.linked = False
        for a in (*PWM, *XB, 0x401F8000):
            u.mem_map(a, 4096)
        for m in PWM:
            for j in range(4):
                write(u, m + 96 * j + 44, 65535, 2)
                write(u, m + 96 * j + 6, 1024, 2)
        for irq in IRQS:
            require(
                read(u, FLASH + 0x1400 + (irq + 16) * 4) == self.sym[f"wave_irq{irq}"] | 1, "vector"
            )
            write(u, IPR + irq, 48, 1)
        for lo, hi in (
            (0x400FC000, 0x400FCFFF),
            (0x401F8000, 0x401F8FFF),
            (XB[0], PWM[-1] + 4095),
            (ISER, IPR + 159),
        ):
            u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.access, begin=lo, end=hi)

    def flush(self):
        for a, (v, size) in self.deferred.items():
            write(self.u, a, v, size)
        self.deferred.clear()

    def reload(self, unit):
        self.flush()
        m = PWM[unit // 4]
        s = m + 96 * (unit % 4)
        mc = read(self.u, m + 392, 2)
        bit = 1 << (unit % 4)
        require(mc & (bit << 8), "reload stopped")
        if mc & bit:
            self.live[unit] = [read(self.u, s + i, 2) for i in (10, 14, 18, 22, 26, 30)]
            write(self.u, m + 392, mc & ~bit, 2)
            write(self.u, s + 36, read(self.u, s + 36, 2) & ~0x4000, 2)
        write(self.u, s + 36, read(self.u, s + 36, 2) | 4096, 2)
        if (
            self.auto
            and read(self.u, s + 42, 2) == 2
            and read(self.u, XB[0], 2) & 127 == 40 + unit
            and read(self.u, XB[0] + 132, 2) & 4
        ):
            self.linked = True
            write(self.u, XB[0] + 132, read(self.u, XB[0] + 132, 2) | 16, 2)

    def access(self, u, op, a, size, v, ctx):
        self.flush()
        require(u.reg_read(UC_ARM_REG_PRIMASK), ("unmasked", hex(a)))
        if XB[0] <= a < PWM[-1] + 4096:
            require(size == 2 and a % 2 == 0, "halfword")
        if op == UC_MEM_WRITE:
            self.trace.append((a, v))
        if ISER <= a < ISER + 400:
            reg = a - ((a - ISER) & 128)
            if op == UC_MEM_WRITE:
                old = self.nvic.get(reg, 0)
                if a != self.ignore:
                    self.nvic[reg] = old & ~v if (a - ISER) & 128 else old | v
            else:
                write(u, a, self.nvic.get(reg, 0))
            return
        if op != UC_MEM_WRITE:
            if self.auto and a == XB[0] + 132 and read(u, PWM[0] + 392, 2) & 256:
                self.reload(0)
            return
        old = read(u, a, size)
        if self.ignore == a:
            self.deferred[a] = (old, size)
        elif a in (XB[0] + 132, XB[0] + 134):
            self.deferred[a] = ((v & 0x0F0F) | (old & 0x1010 & ~v), 2)
        elif a >= PWM[0] and a <= PWM[-1] + 4095:
            base = a & ~4095
            off = a - base
            if off == 392:
                self.deferred[a] = ((v & 0xFF00) | ((old | v) & 15 & ~(v >> 4)), 2)
            elif off == 398:
                self.deferred[a] = ((v & 0xF0F0) | (old & 0xF00) | (old & 15 & ~v), 2)
            elif off < 384 and off % 96 == 36:
                self.deferred[a] = (old & ~(v & 0x3FFF), 2)
            elif off < 384 and off % 96 in (10, 14, 18, 22, 26, 30):
                require(not read(u, base + 392, 2) & (1 << (off // 96)), "write while LDOK")
                f = base + off // 96 * 96 + 36
                write(u, f, read(u, f, 2) | 0x4000, 2)

    def op(self, *args, masked=0):
        self.trace.clear()
        r = self.call(*args, masked=masked)
        self.flush()
        return r

    def claim(self, p):
        k = self.op("resource_claim", p)
        require(k, ("claim", p))
        return p, k

    def release(self, p, k):
        require(self.op("resource_release", p, k) == 1, ("release", p))

    def start(self, p):
        args = self.claim(p)
        require(self.op("pwm_ack", *args) == 1, "ack")
        require(self.op("pwm_start", *args, 300, 100) == 1, ("open", self.trace))
        return args

    def close(self, *args):
        name = "pwm_stop" if args[0] >= XF else "xbar_stop"
        require(self.op(name, *args) == 1, (name, args, self.trace))
        self.release(*args)


def boot():
    d = Board(auto=True)
    d.u.mem_write(RAM, b"\xa5" * d.ram)
    end = d.sym["wave_pass"] & ~1
    d.u.emu_start(d.entry, end, count=100000)
    require(
        d.u.reg_read(UC_ARM_REG_PC) == end
        and d.linked
        and not any(d.nvic.values())
        and not any(d.u.mem_read(d.sym["owners"], 4 * (XF + len(d.desc) + 4))),
        ("boot", hex(d.u.reg_read(UC_ARM_REG_PC)), d.trace[-12:]),
    )
    return d


def profiles(tag):
    d = Board(tag)
    u, op = d.u, d.op
    for p, (unit, mode, pins) in enumerate(d.desc, XF):
        m = PWM[unit // 4]
        s = m + 96 * (unit % 4)
        bit = 1 << (unit % 4)
        irq = VECTORS[unit // 4] + unit % 4
        for _, mux, _, ctl in pins:
            write(u, mux, 5)
            write(u, ctl, 0xABC)
        args = d.claim(p)
        require(not op("resource_claim", XF + unit), "exclusive")
        require(op("pwm_ack", *args) == 1, "fault ack")
        for period, high in [
            (1, 1),
            (65537, 1),
            (0, 0),
            (500, 0),
            (500, 500),
            (500, 501),
            (1 << 31, 3),
            (0xFFFFFFFF, 2),
        ]:
            require(not op("pwm_start", *args, period, high) and not d.trace, "invalid")
        dead = 7 if mode == 4 else 0
        config = (7 << 28) | (dead << 17)
        for bad in [0, 8, 492] if dead else [1]:
            require(not op("pwm_start", *args, 500 | (bad << 17), 8) and not d.trace, "gap")
        require(
            op("pwm_start", *args, config | 65536, 100, masked=p % 2) == 1, ("start", p, d.trace)
        )
        require(
            not op("resource_release", *args)
            and not op("pwm_stop", p, args[1] + 1)
            and not d.trace,
            "pinned",
        )
        require(
            read(u, m + 384, 2) == bit * [0, 256, 16, 1, 272][mode]
            and read(u, s + 4, 2) == (0 if dead else 8192)
            and read(u, s + 6, 2) == 1136
            and read(u, s + 48, 2) == read(u, s + 50, 2) == dead,
            "SM",
        )
        for _, mux, alt, ctl in pins:
            require(read(u, mux) == alt and read(u, ctl) == 48, "pad")
        require(not op("pwm_update", *args, config | 300, 30) and not d.trace, "LDOK")
        d.reload(unit)
        require(d.live[unit] == [65435 if mode == 3 else 32767, 65535, 0, 100, 0, 100], "compare")
        op(f"wave_irq{irq}")
        require(op("pwm_events", *args) == 4096 and not op("pwm_events", *args), "consume")
        require(not op("pwm_update", *args, config | 300, dead) and not d.trace, "width")
        require(
            op("pwm_update", *args, config | 300, 30) == 1 and d.live[unit][1] == 65535, "buffered"
        )
        for _ in range(2):
            d.reload(unit)
            op(f"wave_irq{irq}")
        require(d.live[unit][1] == 299 and op("pwm_events", *args) == 0x5000, "reload overrun")
        d.close(*args)
        require(
            not read(u, m + 392, 2) and not read(u, m + 384, 2) and not any(d.nvic.values()), "idle"
        )
        for _, mux, _, ctl in pins:
            require(read(u, mux) == 5 and read(u, ctl) == 0xABC, "restore")
        require(read(u, IPR + irq, 1) == 48, "NVIC")
        fresh = d.claim(p)
        require(fresh != args and not op("pwm_start", *args, config | 300, 30), "ABA")
        d.release(*fresh)
    return d


def matrix():
    d = Board()
    op, u = d.op, d.u
    total = 0
    for p, (b, out) in enumerate(DESTS):
        a = XB[b] + (out & ~1)
        shift = 8 * (out % 2)
        neighbor = 19 << (8 - shift)
        write(u, a, neighbor, 2)
        args = d.claim(p)
        for bad in (
            (0, 30, 31, 88, 127, 128, 0xFFFFFFFF)
            if not b
            else (0, 2, 3, 4, 5, 10, 11, 58, 64, 0xFFFFFFFF)
        ):
            require(not op("xbar_connect", *args, bad, 0) and not d.trace, ("reserved", b, bad))
        require(not op("xbar_connect", *args, 1, 4 if p < 4 else 1) and not d.trace, "edge mode")
        require(op("xbar_connect", *args, 57 if b else 87, 0, masked=p % 2) == 1, "connect")
        require(read(u, a, 2) == neighbor | ((57 if b else 87) << shift), "selector")
        require(
            not op("resource_release", *args)
            and not op("xbar_connect", *args, 1, 0)
            and not op("xbar_stop", p, args[1] + 1)
            and not d.trace,
            "lease",
        )
        d.close(*args)
        require(read(u, a, 2) == neighbor, "other destination")
        write(u, a, 0, 2)
        total += 1
    for p in (0, 129, 145):
        args = d.claim(p)
        for src in range(128):
            banned = src == 0 or (
                (src > 87 or src in (30, 31) or 40 <= src <= 55)
                if not p
                else (src > 57 or src in (2, 3, 4, 5, 10, 11) or 20 <= src <= 35)
            )
            require(op("xbar_connect", *args, src, 0) == int(not banned), ("source", src, p))
            if not banned:
                require(op("xbar_stop", *args) == 1, "disconnect")
        d.release(*args)
    return total


def interrupts():
    d = Board()
    op, u = d.op, d.u
    n = 0
    for edge in (1, 2, 3):
        for p in (0, 2):
            a = XB[0] + 132 + p
            args = [d.claim(p + i) for i in range(2)]
            for x in args:
                require(op("xbar_connect", *x, 56, edge) == 1, "PIT edge")
            for flags in range(4):
                status = (flags & 1) * 16 + (flags >> 1) * 4096
                write(u, a, read(u, a, 2) | status, 2)
                op(f"wave_irq{116 + p // 2}")
                for i, x in enumerate(args):
                    require(op("xbar_events", *x) == (flags >> i) & 1, "pair")
                n += 1
            write(u, a, read(u, a, 2) | 0x1010, 2)
            d.close(*args[0])
            require(read(u, a, 2) & 4096 and op("xbar_events", *args[1]) == 1, "W1C peer")
            d.close(*args[1])
            require(not read(u, a, 2) and not any(d.nvic.values()), "last edge")
    return n


def fanout():
    d = Board()
    op, u = d.op, d.u
    routes = [d.claim(p) for p in (0, 101, 129, 145)]
    pwm = []
    for unit in range(16):
        args = d.claim(XF + unit)
        pwm.append(args)
        if unit % 4 == 0:
            require(op("pwm_ack", *args) == 1, "init")
        require(op("pwm_start", *args, 1000, 500) == 1, "concurrent")
        for p, k in routes:
            require(
                op("xbar_connect", p, k, (40 if p < 129 else 20) + unit, int(p == 0)) == 1,
                "PWM fanout",
            )
        require(read(u, XB[0] + 102, 2) == (40 + unit) << 8, "ADC_ETC_TRIG00")
        for x in routes:
            require(not op("pwm_stop", *args) and not d.trace, "live fanout")
            require(op("xbar_stop", *x) == 1, "unlink")
    for x in routes:
        d.release(*x)
    # A shared fault cannot be reassigned even when PWM1 itself is idle.
    for m, base in enumerate(PWM):
        irq = VECTORS[m]
        for i in range(4):
            require(read(u, base + 392, 2) & 15 == 15 & ~((1 << i) - 1), "sibling LDOK")
            unit = m * 4 + i
            d.reload(unit)
            op(f"wave_irq{irq + i}")
            require(op("pwm_events", *pwm[unit]) == 4096, "SM vector")
        write(u, base + 398, 0x1F1, 2)
        op(f"wave_irq{irq + 4}")
        for args in pwm[m * 4 : m * 4 + 4]:
            require(
                op("pwm_events", *args) == 0x8001
                and not op("pwm_update", *args, 300, 30)
                and not op("pwm_ack", *args),
                "latched",
            )
            d.close(*args)
        args = d.claim(XF + m * 4)
        require(op("pwm_ack", *args) == 4, "fault live")
        write(u, base + 398, 0xF1, 2)
        require(op("pwm_ack", *args) == 1, "manual recovery")
        d.release(*args)
        if m == 0:
            for pin in (35, 36):
                test = d.claim(pin)
                require(not op("xbar_connect", *test, 56, 0) and not d.trace, "global FAULT2/3")
                d.release(*test)
    require(not any(d.nvic.values()), "NVIC cleanup")
    return len(routes) * len(pwm)


def faults():
    d = Board()
    u, op = d.u, d.op
    b = PWM[0]
    args = d.claim(XF)
    require(op("pwm_ack", *args) == 1, "fault policy")
    for off in (38, 40, 42, 52, 56, 60, 384, 386, 390, 392):
        write(u, b + off, 1, 2)
        require(not op("pwm_start", *args, 2, 1) and not d.trace, ("busy", off))
        write(u, b + off, 0, 2)
    for reg in (ISER + 12, ISER + 268):
        d.nvic[reg] = 1 << 6
        require(not op("pwm_start", *args, 2, 1) and not d.trace, "NVIC occupied")
        d.nvic[reg] = 0
    for addr in (IPR + 102, b + 14, b + 392):
        d.ignore = addr
        require(
            op("pwm_start", *args, 1024, 1) == 4 and not op("resource_release", *args),
            ("failed start", hex(addr)),
        )
        d.ignore = None
        require(op("pwm_stop", *args) == 1, "retry")
    require(op("pwm_start", *args, 2, 1) == 1, "minimum")
    gate = read(u, CLOCK)
    write(u, CLOCK, 0)
    require(not op("pwm_stop", *args) and not op("resource_release", *args), "no clock")
    write(u, CLOCK, gate)
    d.reload(0)
    write(u, b + 36, 0x2001, 2)
    op("wave_irq102")
    require(op("pwm_events", *args) == 0xA000 and read(u, b + 36, 2) == 1, "reload error")
    d.close(*args)
    p = next(i for i, r in enumerate(d.desc, XF) if r[1] == 4)
    unit, _, pins = d.desc[p - XF]
    b = PWM[unit // 4]
    args = d.claim(p)
    require(op("pwm_ack", *args) == 1, "ack")
    d.ignore = pins[1][1]
    require(
        op("pwm_start", *args, 5000 | (2047 << 17), 2500) == 4
        and not op("resource_release", *args),
        "pad failure",
    )
    d.ignore = None
    require(op("pwm_stop", *args) == 1, "recover pad")
    require(op("pwm_start", *args, 5000 | (2047 << 17), 2500) == 1, "maximum dead")
    write(u, b + 398, 0x2F2, 2)
    op(f"wave_irq{VECTORS[unit // 4] + 4}")
    require(
        not read(u, b + 384, 2) and not read(u, b + 392, 2) and op("pwm_events", *args) == 0x8002,
        "pair off",
    )
    d.close(*args)
    x = d.claim(0)
    for a in (XB[0], XB[0] + 132, IPR + 116):
        d.ignore = a
        require(
            op("xbar_connect", *x, 56, 1) == 4 and not op("resource_release", *x), "partial edge"
        )
        d.ignore = None
        require(op("xbar_stop", *x) == 1, "cleanup edge")
    require(op("xbar_connect", *x, 56, 1) == 1, "reconnect")
    d.ignore = XB[0]
    require(op("xbar_stop", *x) == 4 and not op("resource_release", *x), "stuck")
    d.ignore = None
    d.close(*x)
    require(not op("xbar_stop", XF, 1) and not op("pwm_start", 0xFFFFFFFF, 1, 100, 10), "bounds")
    return END - d.low


def paced(tag):
    """Each accepted PWM edge advances one 32-bit minor loop. DREQ stops at 128."""
    d = Board(tag)
    op, u = d.op, d.u
    pulse = d.start(XF)
    for ch, source in enumerate((30, 31, 94, 95)):
        args = d.claim(XF + len(d.desc) + ch)
        require(
            not op("resource_claim", ch) and not op("pwm_start", *args, 20, 10), "IRQ/DMA conflict"
        )
        require(
            not op("xbar_connect", *args, 40, 0) and not op("dma_stream", *args, ch, 0), "unpaced"
        )
        start = op("dma_buffer", *args, ch, 0)
        dst = op("dma_buffer", *args, ch, 1)
        require(start == BUF + 1024 * ch and dst == start + 512, "allocation")
        data = bytes((i * 19 + ch) & 255 for i in range(512))
        u.mem_write(start, data)
        u.mem_write(dst, bytes(512))
        write(u, MUX + 124, source)
        require(not op("xbar_connect", *args, 40, 1), "duplicate DMAMUX")
        write(u, MUX + 124, 0)
        require(op("xbar_connect", *args, 40, 1) == 1, "paced enable")
        require(
            not op("dma_buffer", *args, ch, 1)
            and not op("resource_release", *args)
            and not op("pwm_stop", *pulse),
            "busy chain",
        )
        t = TCD + 32 * ch
        fields = struct.unpack(LAYOUT, u.mem_read(t, 32))
        require(fields == (start, 4, 514, 4, 0, dst, 4, 128, 0, 8, 128), ("TCD", fields))
        ctrl = XB[0] + 132 + (ch & ~1)
        shift = 8 * (ch % 2)
        require(
            read(u, MUX + 4 * ch) == (1 << 31) | source
            and (read(u, ctrl, 2) >> shift) & 15 == 5
            and read(u, XB[0] + ch, 1) == 40
            and read(u, ERQ) & (1 << ch),
            "DEN without IEN",
        )
        for remaining in reversed(range(128)):
            d.reload(0)
            require(read(u, PWM[0] + 42, 2) == 2 and read(u, ERQ) & (1 << ch), "VAL1 trigger")
            write(u, ctrl, read(u, ctrl, 2) | (16 << shift), 2)
            src_addr = read(u, t)
            dst_addr = read(u, t + 16)
            require(
                start <= src_addr <= start + 508 and dst <= dst_addr <= dst + 508, "buffer bounds"
            )
            u.mem_write(dst_addr, bytes(u.mem_read(src_addr, 4)))
            write(u, t, src_addr + 4)
            write(u, t + 16, dst_addr + 4)
            write(u, t + 22, remaining or 128, 2)
            write(u, ctrl, read(u, ctrl, 2) & ~(16 << shift), 2)
        write(u, t + 28, 136, 2)
        write(u, ERQ, read(u, ERQ) & ~(1 << ch))
        require(op("dma_poll", *args, ch) == 2 and u.mem_read(dst, 512) == data, "copy completed")
        write(u, HRS, 1 << ch)
        require(
            op("xbar_stop", *args) == 4
            and not op("resource_release", *args)
            and not (read(u, ctrl, 2) >> shift) & 15,
            "late request",
        )
        write(u, HRS, 0)
        require(op("xbar_stop", *args) == 1 and op("dma_buffer", *args, ch, 1) == dst, "drained")
        require(not read(u, MUX + 4 * ch) and not read(u, XB[0] + ch, 1), "disconnected")
        require(op("xbar_connect", *args, 40, 3) == 1, "restart DMA")
        write(u, ERR, 1 << ch)
        require(op("dma_poll", *args, ch) == 3 and op("xbar_stop", *args) == 3, "bus error")
        d.release(*args)
    d.close(*pulse)
    return END - d.low


def conflicts(d):
    regs, blocks, routes = catalog()
    ps, desc = plans(routes, True)
    other, _ = timer_plans(regs, routes)
    inv = inventory(regs, blocks, routes, ps + other + board(), shared=True)
    require(overlaps(inv["pulse16"], inv["uart"]), "UART")
    require(overlaps(inv["pulse22"], inv["timed38"]), "TMR4 pin 6")
    for i, (unit, _, _) in enumerate(desc, XF):
        args = d.claim(i)
        for j, (unit2, _, _) in enumerate(desc, XF):
            k = d.op("resource_claim", j)
            require(bool(k) == (unit != unit2), "SM exclusion")
            if k:
                d.release(j, k)
        d.release(*args)
    return len(desc) ** 2


if __name__ == "__main__":
    booted = boot()
    compact = profiles("wave_small")
    default = profiles("wave")
    all_pads = profiles("wave_all")
    report = {
        "registers": audit(*catalog()[:2]),
        "vectors": len(IRQS),
        "counters": 16,
        "pwm_pins": len(PINS),
        "additional_shared_pins": len(SHARED),
        "unique_with_quad": len(PINS | SHARED | set(QT_PADS)),
        "outputs": matrix(),
        "irq_patterns": interrupts(),
        "fanout_paths": fanout(),
        "pwm_profile_pairs": conflicts(all_pads),
        "paced_sources": [30, 31, 94, 95],
        "paced_bytes_per_source": 512,
        "observed_stack_bytes": max(
            *(paced(name) for name in ("wave", "wave_small", "wave_all")),
            faults(),
            END - min(booted.low, default.low, all_pads.low),
        ),
        "physical_validation": False,
    }
    for name, d in (("default", default), ("shared", all_pads), ("compact", compact)):
        report[name] = {
            "profiles": len(d.desc) + XF + 4,
            "pairs": sum(m == 4 for _, m, _ in d.desc),
            "image_bytes": d.size,
            "state_bytes": d.ram,
            "hex_sha256": d.digest,
        }
    text = json.dumps(report, indent=2) + "\n"
    print(text)
    (OUT / "wave_report.json").write_text(text)
