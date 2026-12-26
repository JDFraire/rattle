# SPDX-License-Identifier: Apache-2.0
"""Exercise linked Thumb, model register side effects and inject timer events."""

import json

from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_PRIMASK

from dma_test import END, FLASH, OUT, RAM, Device, read, require, write

# isort: split
from dma import plans as dma_plans
from resources import Profile, board, inventory, overlaps
from timers import GPT, GROUPS, PIT, TMR, catalog, check_map, plans

ISER, IPR = 0xE000E100, 0xE000E400
D = json.loads((OUT / "timer_plans.json").read_text())


class Board(Device):
    def __init__(self, image="timers", auto=False):
        super().__init__(image_name=image)
        u = self.u
        self.auto = auto
        self.stuck = False
        self.ignore = None
        self.nvic = {}
        self.visited = set()
        self.deferred = {}
        self.trace = []
        for b in (*GPT, *TMR, 0x401F8000, 0x400AC000):
            u.mem_map(b, 4096)
        self.widths = {
            r["address"]: r["bits"] // 8
            for r in json.loads((OUT / "registers.json").read_text()).values()
            if r["block"] in ("PIT", "GPT1", "GPT2", "TMR1", "TMR2", "TMR3", "TMR4")
        }
        u.hook_add(
            UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.access, begin=0x40000000, end=0x40200000
        )
        u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, self.access, begin=ISER, end=IPR + 160)
        for g, (irq, _, _) in enumerate(GROUPS):
            require(
                read(u, FLASH + 0x1400 + (irq + 16) * 4) == self.sym[f"timer_irq{g}"] | 1, "vector"
            )
            write(u, IPR + irq, 32, 1)

    def flush(self):
        for a, (v, size) in self.deferred.items():
            write(self.u, a, v, size)
        self.deferred.clear()

    def access(self, u, op, a, size, v, ctx):
        self.flush()
        require(u.reg_read(UC_ARM_REG_PRIMASK), "unmasked timer MMIO")
        if a in self.widths:
            require(size == self.widths[a], ("width", hex(a)))
        if ISER <= a < ISER + 400:
            reg = a - ((a - ISER) & 128)
            if op == UC_MEM_WRITE:
                old = self.nvic.get(reg, 0)
                self.nvic[reg] = old & ~v if (a - ISER) & 128 else old | v
            else:
                write(u, a, self.nvic.get(reg, 0))
            return
        if op != UC_MEM_WRITE:
            if self.auto:
                for unit, (b, k, *_) in enumerate(D[:22]):
                    if (
                        k == 0
                        and a == b + 12
                        and read(u, b + 8) == 3
                        or k == 1
                        and a == b + 8
                        and read(u, b + 12) == 1
                    ):
                        write(u, a, 1)
                    elif k == 2 and a == b + 14 and read(u, b + 12, 2) & 0x2000:
                        write(u, a, read(u, a, 2) | 0x8000, 2)
                    else:
                        continue
                    self.visited.add(unit)
            return
        self.trace.append((a, v))
        old = read(u, a, size)
        if a == self.ignore:
            self.deferred[a] = (old, size)
        elif a in GPT and v & 0x8000 and not self.stuck:
            self.deferred[a] = (0, 4)
        elif a in [b + 8 for b in GPT] or a in [PIT + 268 + 16 * i for i in range(4)]:
            self.deferred[a] = (old & ~v, 4)
        elif size == 2 and a % 32 == 14:
            self.deferred[a] = ((v & ~0xA904) | (old & v & 0xA800) | (old & 256), 2)

    def op(self, name, *args, masked=0):
        self.trace.clear()
        result = self.call(name, *args, masked=masked)
        self.flush()
        return result

    def inject(self, p, both=False):
        b, k, mode, _sub, _, _, _, _, _, _, _, _, _, _, _, idx = D[p]
        u = self.u
        if k == 0:
            write(u, b + 12, 1)
        if k == 1:
            if mode == 1:
                write(u, b + 24 + 4 * idx, 0xDEADBEEF)
            write(u, b + 8, ((1 << (2 + idx)) | (32 if both else 0)) if mode == 1 else 1)
        if k == 2:
            if mode == 1:
                write(u, b + 4, 0xCAFE, 2)
            flag = 0x800 if mode == 1 else 0x8000
            write(u, b + 14, read(u, b + 14, 2) | flag | (0x8000 if both else 0), 2)


def profiles():
    d = Board()
    u, op = d.u, d.op
    for p, (
        b,
        k,
        mode,
        sub,
        g,
        unit,
        gate,
        mask,
        mux,
        alt,
        pad,
        sel,
        daisy,
        gpr,
        bit,
        index,
    ) in enumerate(D):
        saved = {a: 0x15 for a in (mux, pad, sel) if a}
        for a, v in saved.items():
            write(u, a, v)
        key = op("resource_claim", p)
        require(key and not op("resource_claim", unit), "exclusive")
        args = p, key
        val = 3 if mode == 1 else (65536 if k == 2 else 0xFFFFFFFF)
        for bad in (
            [0, 4, 0xFFFFFFFF] if mode == 1 else [0, 1] + ([65537, 0xFFFFFFFF] if k == 2 else [])
        ):
            require(not op("timer_start", *args, bad, 128) and not d.trace, ("bad period", p, bad))
        if bit:
            write(u, gpr, bit)
            require(not op("timer_start", *args, val, 128) and not d.trace, "foreign selector")
            write(u, gpr, 0)
        require(not op("timer_start", *args, val, 129) and not d.trace, "priority")
        require(op("timer_start", *args, val, 128, masked=p % 2) == 1, ("start", p, d.trace))
        require(
            not op("resource_release", *args) and not op("timer_start", *args, val, 128), "busy"
        )
        require(not op("timer_stop", p, key + 1) and not d.trace, "foreign")
        if mux:
            require(read(u, mux) == alt and read(u, pad) == (0x10000 if mode == 1 else 48), "route")
            if sel:
                require(read(u, sel) == daisy, "daisy")
        if k == 0:
            require(read(u, b) == val - 1 and read(u, b + 8) == 3, "PIT")
        elif k == 1:
            expected = 67 | (
                512 | (val << (14 + index * 2))
                if mode == 1
                else 1 << (17 + 3 * index)
                if mode == 2
                else 0
            )
            require(read(u, b) == expected, ("GPT", p, hex(read(u, b)), hex(expected)))
            if mode != 1:
                require(
                    read(u, b + 16) == val - 1
                    and (not index or read(u, b + 12 + 4 * index) == val - 1),
                    "OCR",
                )
        else:
            expected = 0x3000 | (sub << 7) if mode == 1 else 0x3020 | (3 if mode == 2 else 0)
            require(read(u, b + 12, 2) == expected and read(u, b, 2) == 65535, ("TMR", p))
        size = 2 if k == 2 else 4
        write(u, b + [4, 36, 10][k], 1234, size)
        require(op("timer_count", *args) == 1234, "read")
        d.inject(p, True)
        op("timer_irq" + g[-1])
        expect = 6 if mode == 1 else 1
        require(
            op("timer_events", *args) == expect and not op("timer_events", *args),
            ("events", p, d.trace),
        )
        if mode == 1:
            require(op("timer_capture", *args) == (0xCAFE if k == 2 else 0xDEADBEEF), "capture")
        for _ in range(2):
            d.inject(p)
            op("timer_irq" + g[-1])
        require(op("timer_events", *args) == (10 if mode == 1 else 9), ("overrun", p))
        require(op("timer_stop", *args) == 1 and op("resource_release", *args) == 1, ("stop", p))
        require(
            all(read(u, a) == v for a, v in saved.items()) and not read(u, gate) & mask, "restore"
        )
        key2 = op("resource_claim", p)
        require(key2 != key and not op("timer_start", *args, val, 128), "ABA")
        if k == 2 and mode == 2:
            require(
                not op("timer_pwm", p, key2, 1, 4) and not op("timer_pwm", p, key2, 2, 65537),
                "bad PWM",
            )
            require(
                op("timer_pwm", p, key2, 17, 65536)
                and read(u, b, 2) == 16
                and read(u, b + 2, 2) == 65535
                and read(u, b + 12, 2) == 0x3024
                and op("timer_stop", p, key2),
                "PWM",
            )
        require(op("resource_release", p, key2), "idle")
    return END - d.low


def demo():
    d = Board(auto=True)
    d.u.mem_write(RAM, b"\xa5" * d.ram)
    stop = d.sym["timer_pass"] & ~1
    d.u.emu_start(d.entry, stop, count=500000)
    require(
        d.u.reg_read(UC_ARM_REG_PC) == stop
        and len(d.visited) == 22
        and not any(d.nvic.values())
        and not any(d.u.mem_read(d.sym["owners"], len(D) * 4)),
        ("boot", d.visited, hex(d.u.reg_read(UC_ARM_REG_PC))),
    )
    return d


def simultaneous():
    d = Board()
    op, u = d.op, d.u
    keys = [op("resource_claim", p) for p in range(22)]
    require(all(keys), "shared blocks")
    write(u, PIT, 3)
    for b in TMR:
        write(u, b + 30, 5, 2)
    patterns = 0
    for group, (irq, first, count) in enumerate(GROUPS):
        bank = ISER + 4 * (irq // 32)
        bit = 1 << (irq % 32)
        for reg in (bank, bank + 256):
            d.nvic[reg] = bit
            require(
                not op("timer_start", first, keys[first], 13, 128) and not d.trace, "foreign NVIC"
            )
            d.nvic[reg] = 0
        for i in range(count):
            p = first + i
            if i:
                require(
                    not op("timer_once", p, keys[p], 2, 144) and not d.trace, "priority mismatch"
                )
            require(
                op("timer_start", p, keys[p], 2, 128) == 1 and d.nvic[bank] & bit, "shared enable"
            )
        for pending in range(1 << count):
            for i in range(count):
                if pending >> i & 1:
                    d.inject(first + i)
            op(f"timer_irq{group}")
            for i in range(count):
                p = first + i
                require(
                    read(u, d.sym["timer_slots"] + 32 * p + 4) == (pending >> i & 1),
                    "IRQ isolation",
                )
                require(op("timer_events", p, keys[p]) == (pending >> i & 1), "consume")
            patterns += 1
    for group, (irq, first, count) in enumerate(GROUPS):
        for i in reversed(range(count)):
            p = first + i
            require(
                not op("resource_release", p, keys[p])
                and op("timer_stop", p, keys[p])
                and op("resource_release", p, keys[p]),
                "close",
            )
            require(read(u, IPR + irq, 1) == (128 if i else 32), "priority restore")
            if count == 4:
                d.inject(p)
                op(f"timer_irq{group}")
                require(not d.trace, "foreign pending")
                b = D[p][0]
                if first == 0:
                    write(u, b + 12, 0)
                else:
                    write(u, b + 14, 0, 2)
    require(
        read(u, PIT) == 3
        and all(read(u, b + 30, 2) == 5 for b in TMR)
        and not any(d.nvic.values()),
        "restore",
    )
    return patterns


def failures():
    d = Board()
    op, u = d.op, d.u
    require(
        not op("timer_start", len(D), 1, 20, 128) and not op("timer_start", 0, 0, 2, 0), "invalid"
    )
    k = op("resource_claim", 4)
    d.stuck = True
    require(
        op("timer_start", 4, k, 24, 0) == 4
        and not op("resource_release", 4, k)
        and op("timer_stop", 4, k) == 4,
        "timeout",
    )
    d.stuck = False
    write(u, GPT[0], 0)
    require(op("timer_stop", 4, k) == 1 and op("resource_release", 4, k), "recover")
    for p in (0, 4, 6):
        b, kind, _, _, g, _, gate, *_ = D[p]
        k = op("resource_claim", p)
        args = p, k
        busy = b + [8, 0, 12][kind]
        width = 2 if kind == 2 else 4
        write(u, busy, 1, width)
        require(not op("timer_once", *args, 8, 0) and not d.trace, "busy channel")
        write(u, busy, 0, width)
        d.ignore = b if kind != 1 else b + 12
        require(
            op("timer_start", *args, 123, 128) == 4 and not op("resource_release", *args),
            "readback",
        )
        d.ignore = None
        require(op("timer_stop", *args) == 1, "partial cleanup")
        d.ignore = IPR + GROUPS[int(g[-1])][0]
        require(
            op("timer_start", *args, 123, 128) == 4 and not op("resource_release", *args),
            "priority readback",
        )
        d.ignore = None
        require(op("timer_stop", *args) == 1, "NVIC cleanup")
        d.ignore = None
        require(op("timer_once", *args, 13, 0) == 1, "once")
        original = read(u, gate)
        write(u, gate, 0)
        require(not op("timer_stop", *args) and not op("resource_release", *args), "lost clock")
        op("timer_irq" + g[-1])
        require(not d.trace, "clockless IRQ")
        write(u, gate, original)
        d.inject(p)
        op("timer_irq" + g[-1])
        require(
            op("timer_events", *args) == 1
            and not op("timer_events", *args)
            and not op("resource_release", *args),
            "one shot",
        )
        require(op("timer_stop", *args) == 1 and op("resource_release", *args), "retry")
        k = op("resource_claim", p)
        require(op("timer_once", p, k, 11, 0) == 1, "once retry")
        d.ignore = busy
        d.inject(p)
        op("timer_irq" + g[-1])
        require(not op("resource_release", p, k), "failed one-shot is pinned")
        d.ignore = None
        require(
            op("timer_events", p, k) == 17 and not op("timer_events", p, k), "report once and fault"
        )
        require(op("timer_stop", p, k) == 1, "stop after retry")
        require(op("timer_start", p, k, 77, 240) == 1, "restart")
        d.ignore = busy
        require(op("timer_stop", p, k) == 4 and not op("resource_release", p, k), "failed disable")
        d.ignore = None
        require(op("timer_stop", p, k) == 1 and op("resource_release", p, k), "disarm retry")


def capture_edges():
    d = Board()
    op, u = d.op, d.u
    total = 0
    for p, row in enumerate(D):
        b, kind, mode = row[:3]
        if mode != 1:
            continue
        key = op("resource_claim", p)
        require(key, "capture lease")
        args = p, key
        if kind == 2:
            write(u, b + 24, 1, 2)
            require(not op("timer_start", *args, 1, 64) and not d.trace, "DMA in use")
            write(u, b + 24, 0, 2)
        for addr in (row[8], row[11]):
            if addr:
                write(u, addr, 0x15)
                d.ignore = addr
                require(
                    op("timer_start", *args, 1, 64) == 4 and not op("resource_release", *args),
                    "mux readback",
                )
                d.ignore = None
                require(op("timer_stop", *args) == 1 and read(u, addr) == 0x15, "mux recovery")
        for edge in (1, 2, 3):
            require(op("timer_start", *args, edge, 64) == 1, "arm capture")
            if kind == 2:
                status = read(u, b + 14, 2)
                require((status >> 6) & 3 == edge, "TMR edge")
                # Disabled TOF must survive clearing IEF, even on injected faults.
                write(u, b + 14, status | 0x2000, 2)
            else:
                require((read(u, b) >> (14 + 2 * row[15])) & 3 == edge, "GPT edge")
            d.inject(p)
            if kind == 1:
                write(u, b + 8, read(u, b + 8) | 2)
            require(
                op("timer_events", *args) == 2 and not op("timer_events", *args), "poll capture"
            )
            require(
                read(u, b + 14, 2) & 0x2000 if kind == 2 else read(u, b + 8) == 2, "foreign status"
            )
            require(op("timer_stop", *args) == 1, "stop capture")
            total += 1
        require(op("resource_release", *args), "release capture")
    return total


def conflicts():
    args = catalog()
    profiles, _ = plans(args[0], args[2])
    dma = dma_plans("dma", Profile, board)
    inv = inventory(*args, profiles + dma)
    for p in profiles[:4]:
        for other in dma[-4:]:
            require(overlaps(inv[p.name], inv[other.name]), "PIT vs DMA")
    require(overlaps(inv["timed22"], inv["spi"]), "pin 10")
    d = Board()
    total = 0
    for i, row in enumerate(D):
        key = d.op("resource_claim", i)
        for j, other in enumerate(D):
            probe = d.op("resource_claim", j)
            blocked = row[5] == other[5] or (row[8] != 0 and row[8] == other[8])
            require(bool(probe) != blocked, ("conflict", i, j))
            if probe:
                require(d.op("resource_release", j, probe), "probe")
            total += 1
        require(d.op("resource_release", i, key), "release")
    return total


if __name__ == "__main__":
    d = demo()
    failures()
    report = {
        "channels": len(d.visited),
        "profiles": len(D),
        "registers": check_map(catalog()[0]),
        "vectors": len(GROUPS),
        "pending_patterns": simultaneous(),
        "ordered_pairs": conflicts(),
        "capture_edge_cases": capture_edges(),
        "image_bytes": d.size,
        "state_bytes": d.ram,
        "observed_stack_bytes": max(END - d.low, profiles()),
        "hex_sha256": d.digest,
        "physical_validation": False,
    }
    text = json.dumps(report, indent=2) + "\n"
    print(text)
    (OUT / "timers.json").write_text(text)
