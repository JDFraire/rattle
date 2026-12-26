# SPDX-License-Identifier: Apache-2.0
"""Compile the RT1062 timer plans and vector map into the board image."""

import json
import subprocess
from pathlib import Path

from catalog import OUT, catalog, gates, reserve
from native import CROSS, build, mir, require
from resources import Profile, policies, tables

PIT = 0x40084000
GPT = (0x401EC000, 0x401F0000)
TMR = tuple(0x401DC000 + i * 0x4000 for i in range(4))
GROUPS = ((122, 0, 4), (100, 4, 1), (101, 5, 1), *((133 + i, 6 + 4 * i, 4) for i in range(4)))
# Explicitly exclude the memory and SD pads. A pin may have several profiles.
QT_PADS = {10: 6, 12: 7, 11: 8, 13: 10, 19: 14, 18: 15, 14: 16, 15: 17, 6: 19, 9: 20}
GPT_PADS = {
    30: (4, 2, 3),
    31: (4, 2, 2),
    15: (5, 1, 1),
    40: (5, 1, 2),
    41: (5, 2, 1),
    17: (5, 2, 2),
    16: (5, 2, 3),
}


def check_map(regs):
    seen = set()

    def check(name, addr, width=32, access="read-write"):
        r = regs[name]
        require(
            (r["address"], r["bits"], r["access"]) == (addr, width, access)
            and addr % (width // 8) == 0,
            name,
        )
        seen.add(name)

    check("pit_mcr", PIT)
    for i in range(4):
        for k, n in enumerate(("ldval", "cval", "tctrl", "tflg")):
            check(
                f"pit_timer_{i}_{n}",
                PIT + 256 + 16 * i + 4 * k,
                32,
                "read-only" if k == 1 else "read-write",
            )
    for i, b in enumerate(GPT, 1):
        for k, n in enumerate(
            ["cr", "pr", "sr", "ir", "ocr1", "ocr2", "ocr3", "icr1", "icr2", "cnt"]
        ):
            check(f"gpt{i}_{n}", b + 4 * k, 32, "read-only" if k >= 7 else "read-write")
    for i, b in enumerate(TMR, 1):
        check(f"tmr{i}_enbl", b + 30, 16)
        for j in range(4):
            for k, n in enumerate(
                [
                    "comp1",
                    "comp2",
                    "capt",
                    "load",
                    "hold",
                    "cntr",
                    "ctrl",
                    "sctrl",
                    "cmpld1",
                    "cmpld2",
                    "csctrl",
                    "filt",
                    "dma",
                ]
            ):
                check(f"tmr{i}_{n}{j}", b + 32 * j + 2 * k, 16)
    return len(seen)


def plans(regs, routes):
    clocks = gates(regs)
    descriptors = []
    profiles = []

    def add(unit, mode=0, pin=None, index=0):
        group = next(
            g for g, (_, first, count) in enumerate(GROUPS) if first <= unit < first + count
        )
        sub = unit - GROUPS[group][1]
        if unit < 4:
            kind, block, base, clock = 0, "PIT", PIT + 256 + 16 * sub, ("pit",)
        elif unit < 6:
            name = f"gpt{unit - 3}"
            kind, block, base, clock = 1, name.upper(), GPT[unit - 4], (name, name + "s")
        else:
            kind, block, base, clock = (
                2,
                f"TMR{group - 2}",
                TMR[group - 3] + 32 * sub,
                (f"timer{group - 2}",),
            )
        bank, mask = clocks[clock[0]]
        if kind == 1:
            require(clocks[clock[1]][0] == bank, "GPT gates")
            mask |= clocks[clock[1]][1]
        args = ()
        mux = alt = pad = selector = daisy = gpr = bit = 0
        if pin is not None:
            if kind == 1:
                signal = block + ("_CAPTURE" if mode == 1 else "_COMPARE") + str(index)
                if mode == 1:
                    gpr = regs["iomuxc_gpr_gpr5"]["address"]
                    bit = 1 << (22 + index)
            else:
                signal = f"QTIMER{group - 2}_TIMER{sub}"
                if mode == 1:
                    gpr = regs["iomuxc_gpr_gpr6"]["address"]
                    bit = 1 << (unit - 6)
            args = (f"{pin}:{signal}",)
            (route,) = reserve(routes, args)
            mux, alt, selector, daisy, pad = [int(x, 0) for x in route[3:]]
        p = len(profiles)
        profiles.append(
            Profile(
                f"timed{p}",
                (block,) if kind == 1 else (),
                clock,
                args,
                uses=("NVIC",) if kind == 1 else (block, "NVIC"),
                timers=() if kind == 1 else ((block, sub),),
            )
        )
        descriptors.append(
            [
                base,
                kind,
                mode,
                sub,
                f"group{group}",
                unit,
                regs[bank]["address"],
                mask,
                mux,
                alt,
                pad,
                selector,
                daisy,
                gpr,
                bit,
                index,
            ]
        )

    for unit in range(22):
        add(unit)
    for pin, unit in QT_PADS.items():
        for mode in (1, 2):
            add(unit, mode, pin)
    for pin, (unit, mode, index) in GPT_PADS.items():
        add(unit, mode, pin, index)
    return profiles, descriptors


def main():
    regs, blocks, routes = catalog()
    check_map(regs)
    profiles, desc = plans(regs, routes)
    lines = [
        tables(regs, blocks, routes, profiles),
        ".equ TIMER_MANAGED, 1",
        '.section .rodata.timers,"a"',
        ".balign 4",
        "timer_plans:",
    ]
    for row in desc:
        lines.append(".word " + ", ".join(map(str, row)))
    vectors = ["fault"] * 174
    for g, (irq, first, count) in enumerate(GROUPS):
        vectors[irq + 14] = f"timer_irq{g}"
        lines.append(f"group{g}: .word {irq},{first},{count},timer_groups+{g * 8}")
    (OUT / "timer_vectors.s").write_text("".join(f".word {x}\n" for x in vectors))
    (OUT / "timer_plans.json").write_text(json.dumps(desc))
    (OUT / "timer.s").write_text(
        "\n".join(lines) + "\n" + Path("timers.s").read_text() + Path("resources.s").read_text()
    )

    def assemble(name, source, *flags):
        subprocess.run(
            [CROSS + "as", "-mcpu=cortex-m7", "-mthumb", *flags, "-o", OUT / (name + ".o"), source],
            check=True,
        )

    assemble("timer", OUT / "timer.s")
    assemble("timer_board", "../baremetal/board.s", "--defsym", "RATTLE_TIMERS=1")
    bus = mir("bus.rt", OUT / "timer_bus.rtm")
    policies("timer", bus)
    build(OUT / "timer_share", Path("gpio_owner.rt").read_text(), set(), bus)
    build(OUT / "timer_policy", Path("timer_policy.rt").read_text(), set(), bus, fold_timer=True)
    build(
        OUT / "timer_client",
        Path("timer_client.rt").read_text(),
        set(),
        mir("gpio_api.rt", OUT / "timer_api.rtm"),
        client=True,
    )


if __name__ == "__main__":
    main()
