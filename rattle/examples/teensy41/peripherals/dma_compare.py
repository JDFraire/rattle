# SPDX-License-Identifier: Apache-2.0
"""Compare scalar decisions only. No DMA timing or peripheral throughput inferred."""

import json
import random
from pathlib import Path

from elftools.elf.elffile import ELFFile
from unicorn import UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB, Uc
from unicorn.arm_const import (
    UC_ARM_REG_LR,
    UC_ARM_REG_PC,
    UC_ARM_REG_R0,
    UC_ARM_REG_R1,
    UC_ARM_REG_R2,
    UC_ARM_REG_R3,
    UC_ARM_REG_SP,
    UC_CPU_ARM_CORTEX_M7,
)

from catalog import OUT
from native import build, mir, require

BASE, SP = 0x100000, 0x20280000


def cases(name):
    rng = random.Random(1062)
    edge = (0, 1, 2, 3, 4, 127, 128, 255, 256, 508, 511, 512, 513, 516, 1 << 31, 0xFFFFFFFF)
    if name == "dma_length":
        for n in (*range(517), *edge):
            for s in [0, 20]:
                yield (n, s), n if n <= 512 and n % 4 == 0 and (not s or n == 512) else 0
    elif name == "dma_route":
        for n in (*range(256), *edge):
            yield (n,), (n | 0x80000000) if 0 < n <= 127 else 0
    elif name == "dma_result":
        for csr in range(256):
            for errors in [0, 1, 2, 1 << 31]:
                mask = 1 << (csr % 32)
                yield (csr, errors, mask), 3 if errors & mask else 2 if csr & 193 == 128 else 1
    else:
        for csr in range(256):
            for r, mux in [(0, 0), (0xFFFFFFFF, 0), (0, 1), (1, 0)]:
                mask = 1 << (csr % 32)
                yield (csr, r, mask, mux), int(not (csr & 65 or r & mask or mux))
    for _ in range(512):
        a, b, c, d = (rng.getrandbits(32) for _ in range(4))
        if name == "dma_quiet":
            yield (a, b, c, d), int(not (a & 65 or b & c or d))
        elif name == "dma_result":
            yield (a, b, c), 3 if b & c else 2 if a & 193 == 128 else 1
        elif name == "dma_length":
            yield (a, b), a if a <= 512 and a % 4 == 0 and (not b or a == 512) else 0
        else:
            yield (a,), (a | 0x80000000) if 0 < a <= 127 else 0


def measure(path, name, samples):
    with path.open("rb") as stream:
        e = ELFFile(stream)
        sym = e.get_section_by_name(".symtab").get_symbol_by_name(name)[0]
        section = e.get_section(sym["st_shndx"])
        offset = (sym["st_value"] & ~1) - section["sh_addr"]
        size = sym["st_size"]
        # Include literal pools following generic function bodies.
        code = section.data()[offset:]
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    u.mem_map(BASE, (len(code) + 4095) & ~4095)
    u.mem_map(SP - 4096, 4096)
    u.mem_write(BASE, code)
    depths = []
    u.hook_add(UC_HOOK_CODE, lambda cpu, *_: depths.append(SP - cpu.reg_read(UC_ARM_REG_SP)))
    counts = []
    stack = 0
    for args, expected in samples:
        depths.clear()
        for reg, arg in zip([UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3], args):
            u.reg_write(reg, arg)
        u.reg_write(UC_ARM_REG_SP, SP)
        u.reg_write(UC_ARM_REG_LR, 0x80001)
        u.emu_start(BASE | 1, 0x80000, count=512)
        require(
            u.reg_read(UC_ARM_REG_R0) == expected
            and u.reg_read(UC_ARM_REG_PC) == 0x80000
            and u.reg_read(UC_ARM_REG_SP) == SP,
            (path, name, args, expected),
        )
        counts.append(len(depths))
        stack = max(stack, max(depths))
    return counts, {
        "text_bytes": size,
        "stack_bytes": stack,
        "min_instructions": min(counts),
        "max_instructions": max(counts),
    }


if __name__ == "__main__":
    build(
        OUT / "dma_generic",
        Path("dma_policy.rt").read_text(),
        set(),
        mir("bus.rt", OUT / "raw_bus.rtm"),
    )
    out = {}
    for name in ("dma_result", "dma_quiet", "dma_route", "dma_length"):
        samples = list(cases(name))
        generic, raw = measure(OUT / "dma_generic.o", name, samples)
        actual, stats = measure(OUT / "dma.elf", name, samples)
        controls = [measure(OUT / ("d_" + o + ".o"), name, samples) for o in ("O2", "O3", "Os")]
        best = [min(row) for row in zip(*(c[0] for c in controls))]
        baseline = {k: min(c[1][k] for c in controls) for k in stats}
        require(
            all(a <= b for a, b in zip(actual, best))
            and all(stats[k] <= baseline[k] for k in stats),
            (name, stats, baseline),
        )
        wins = sum(a < b for a, b in zip(actual, best))
        require(name not in ("dma_length", "dma_route") or wins > 0, name)
        require(name != "dma_quiet" or stats["text_bytes"] < baseline["text_bytes"], name)
        out[name] = {
            "cases": len(samples),
            "fewer_instructions": wins,
            "generic": raw,
            "rattle": stats,
            "cpp_best": baseline,
        }
    text = json.dumps(out, indent=2) + "\n"
    print(text)
    (OUT / "dma_compare.json").write_text(text)
