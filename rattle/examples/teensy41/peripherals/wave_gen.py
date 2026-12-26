# SPDX-License-Identifier: Apache-2.0
"""Generate RT1062 profiles, interrupt entries and C constants from the SVD."""

import json
import re
import subprocess
from pathlib import Path

from catalog import OUT, catalog, gates
from dma import engine
from native import CROSS, build, mir, require
from resources import Profile, policies, tables
from wave_lower import SMALL, TREES

PWM = tuple(0x403DC000 + i * 0x4000 for i in range(4))
XB = (0x403BC000, 0x403C0000, 0x403C4000)
NAMES = ("XBARA1", "XBARB2", "XBARB3")
VECTORS = (102, 137, 142, 147)
DESTS = [(i, d) for i in range(3) for d in range(131 if not i else 16) if i or d not in (24, 25)]
SHARED = {42, 43, 44, 45, 46, 47, 51, 54}
PINS = {0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 22, 23, 24, 25, 28, 29, 33, 36, 37}


# The single-submodule lease also excludes duplicate pads bonded to the same signal.
def plans(routes, shared=False):
    profiles = []
    desc = []
    for i, d in DESTS:
        b = NAMES[i]
        profiles.append(
            Profile(
                f"cross{i}_{d}",
                (),
                (f"xbar{i + 1}",),
                uses=(b, "NVIC") if i == 0 and d < 4 else (b,),
                outputs=((b, d),),
            )
        )

    def add(unit, mode, pads):
        block = f"PWM{unit // 4 + 1}"
        req = tuple(f"{r[0]}:{r[2]}" for r in pads)
        profiles.append(
            Profile(
                f"pulse{len(desc)}",
                (),
                (block.lower(),),
                req,
                uses=(block, "NVIC"),
                outputs=((block, unit % 4),),
            )
        )
        desc.append([unit, mode, [[r[0], int(r[3], 0), int(r[4], 0), int(r[7], 0)] for r in pads]])

    for unit in range(16):
        add(unit, 0, [])
    pairs = {}
    selected = set()
    for r in sorted(routes):
        m = re.fullmatch(r"FLEXPWM([1-4])_PWM([ABX])0([0-3])", r[2])
        if not m or r[0] not in (PINS | SHARED if shared else PINS):
            continue
        n, ch, sm = m.groups()
        unit = (int(n) - 1) * 4 + int(sm)
        add(unit, "-ABX".index(ch), [r])
        selected.add(r[0])
        pairs.setdefault(unit, {})[ch] = r
    require(selected == (PINS | SHARED if shared else PINS), "missing PWM pad")
    for unit, channels in sorted(pairs.items()):
        if {"A", "B"} <= channels.keys():
            add(unit, 4, [channels["A"], channels["B"]])
    for n in range(4):
        profiles.append(
            Profile(
                f"paced{n}",
                (),
                ("xbar1",),
                uses=("XBARA1",),
                outputs=(("XBARA1", n),),
                dma=(n,),
                requests=("xbar",),
            )
        )
    return profiles, desc


def audit(regs, blocks):
    clocks = gates(regs)
    count = 0

    def check(k, a, ro=False):
        nonlocal count
        r = regs[k]
        require(
            (r["address"], r["bits"], r["access"]) == (a, 16, "read-only" if ro else "read-write"),
            k,
        )
        count += 1

    for i, base in enumerate(PWM):
        b = f"PWM{i + 1}"
        require(clocks[b.lower()] == ["ccm_ccgr4", 3 << (16 + 2 * i)], b)
        require(
            [v for _, v in blocks[b]["interrupts"]] == list(range(VECTORS[i], VECTORS[i] + 5)), b
        )
        for s in range(4):
            names = [
                "cnt",
                "init",
                "ctrl2",
                "ctrl",
                "-",
                "val0",
                "fracval1",
                "val1",
                "fracval2",
                "val2",
                "fracval3",
                "val3",
                "fracval4",
                "val4",
                "fracval5",
                "val5",
                "frctrl",
                "octrl",
                "sts",
                "inten",
                "dmaen",
                "tctrl",
                "dismap0",
                "-",
                "dtcnt0",
                "dtcnt1",
                "captctrla",
                "captcompa",
                "captctrlb",
                "captcompb",
                "captctrlx",
                "captcompx",
            ]
            names += [f"cval{n}{suffix}" for n in range(6) for suffix in ("", "cyc")]
            for j, name in enumerate(names):
                if name != "-":
                    check(f"pwm{i + 1}_sm_{s}_sm{name}", base + 96 * s + 2 * j, j == 0 or j >= 32)
        for j, name in enumerate(
            [
                "outen",
                "mask",
                "swcout",
                "dtsrcsel",
                "mctrl",
                "mctrl2",
                "fctrl0",
                "fsts0",
                "ffilt0",
                "ftst0",
                "fctrl20",
            ]
        ):
            check(f"pwm{i + 1}_{name}", base + 384 + 2 * j)
    for i, b in enumerate(NAMES):
        require(clocks[f"xbar{i + 1}"] == ["ccm_ccgr2", 3 << (22, 24, 14)[i]], b)
        for j in range(8 if i else 66):
            k = f"{b.lower()}_sel{j}"
            check(k, XB[i] + 2 * j)
            for lane in range(2):
                require(regs[k]["fields"][f"SEL{2 * j + lane}"][:2] == [8 * lane, 6 if i else 7], k)
    for j in range(2):
        check(f"xbara1_ctrl{j}", XB[0] + 132 + 2 * j)
    require([v for _, v in blocks["XBARA1"]["interrupts"]] == [116, 117], "XBAR IRQ")
    return count


def main():
    regs, blocks, routes = catalog()
    print("audited", audit(regs, blocks), "registers")
    bus = mir("bus.rt", OUT / "wave_bus.rtm")
    policies("wave", bus)
    build(OUT / "wave_dma_policy", Path("dma_policy.rt").read_text(), set(), bus, fold_dma=True)
    build(OUT / "wave_policy", Path("wave_policy.rt").read_text(), set(), bus, special=TREES)
    build(OUT / "wave_small", Path("wave_policy.rt").read_text(), set(), bus, special=SMALL)
    build(
        OUT / "wave_client",
        Path("wave_client.rt").read_text(),
        set(),
        mir("gpio_api.rt", OUT / "wave_api.rtm"),
        client=True,
    )

    def assemble(name, path, *flags):
        subprocess.run(
            [CROSS + "as", "-mcpu=cortex-m7", "-mthumb", *flags, "-o", OUT / (name + ".o"), path],
            check=True,
        )

    vectors = ["fault"] * 174
    stubs = [
        ".syntax unified",
        ".thumb",
        ".text",
        ".global resource_reset, owners, wave_pass, wave_fail",
        ".thumb_func",
        "wave_pass: wfe",
        "b wave_pass",
        ".thumb_func",
        "wave_fail: b wave_fail",
    ]
    for irq in [116, 117] + [v + i for v in VECTORS for i in range(5)]:
        name = f"wave_irq{irq}"
        vectors[14 + irq] = name
        stubs.extend(
            [f".global {name}", ".thumb_func", name + ":", f"movs r0,#{irq}", "b wave_dispatch"]
        )
    (OUT / "wave_vectors.s").write_text("".join(f".word {v}\n" for v in vectors))
    assemble("wave_board", "../baremetal/board.s", "--defsym", "RATTLE_WAVE=1")
    for shared, tag in enumerate(("wave", "wave_all")):
        profiles, desc = plans(routes, shared)
        require(len(profiles) < 256 and len(DESTS) == 161, "layout")
        (OUT / (tag + ".json")).write_text(json.dumps(desc))
        fields = [f"#define COUNT {len(profiles)}", "static const struct Plan plans[] = {"]
        for unit, mode, pads in desc:
            pins = [f"{{{mux},{alt},{ctrl}}}" for _, mux, alt, ctrl in pads] or ["{0,0,0}"]
            fields.append("{" + f"{unit},{mode}," + "{" + ",".join(pins) + "}},")
        (OUT / (tag + ".h")).write_text("\n".join(fields + ["};", ""]))
        source = (
            tables(regs, blocks, routes, profiles, shared=shared)
            + "\n.equ WAVE_MANAGED,1\n"
            + "\n".join(stubs)
            + "\n"
            + engine(regs, profiles, False, mixed=True)
            + Path("resources.s").read_text()
        )
        path = OUT / (tag + "_manager.s")
        path.write_text(source)
        assemble(tag + "_manager", path)


if __name__ == "__main__":
    main()
