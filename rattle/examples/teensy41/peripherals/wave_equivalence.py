# SPDX-License-Identifier: Apache-2.0
"""Check three linked images against MIR and solve lane isolation separately."""

from pathlib import Path

import z3 as z
from elftools.elf.elffile import ELFFile

from catalog import OUT
from dma_equivalence import compare, machine, reference
from native import BUS, parse, require, unpack
from wave_lower import TREES


def selector(code, start, src):
    # Exact Thumb-1 encodings for CMP, BHI, ADR, LDRB, BX LR, MOVS, BX LR, NOP.
    # Check branch offset and PC alignment, then model each byte as immutable.
    require(
        start % 4 == 0
        and code[1:16] == bytes.fromhex("28 02 d8 02 a1 08 5c 70 47 00 20 70 47 00 bf"),
        "selector instructions",
    )
    limit = code[0]
    require(len(code) == 17 + limit, "out-of-bounds selector read")
    out = z.BitVecVal(0, 32)
    for i, b in enumerate(code[16:]):
        out = z.If(src == i, z.BitVecVal(b, 32), out)
    return z.If(z.UGT(src, limit), z.BitVecVal(0, 32), out)


def prove(image):
    prefix = OUT / ("wave_small" if image == "wave_small" else "wave_policy")
    require(
        prefix.with_suffix(".rt").read_text()
        == Path("bus.rt").read_text() + "\n" + Path("wave_policy.rt").read_text(),
        "stale wave source",
    )
    items, _ = unpack(prefix.with_suffix(".rtm").read_bytes())
    inputs = z.BitVecs("r0 r1 r2 r3", 32)
    checked = set()
    with (OUT / (image + ".elf")).open("rb") as f:
        elf = ELFFile(f)
        for _, name, data in items:
            if name in BUS:
                continue
            (sym,) = elf.get_section_by_name(".symtab").get_symbol_by_name(name)
            section = elf.get_section(sym["st_shndx"])
            start = sym["st_value"] & ~1
            offset = start - section["sh_addr"]
            code = section.data()[offset : offset + sym["st_size"]]
            expected = reference(parse(data), inputs)
            solver = z.Solver()
            lookup = name in ("xbar_a", "xbar_b") and image != "wave_small"
            actual = selector(code, start, inputs[0]) if lookup else machine(code, start, inputs)
            if lookup:
                bad = code[:18] + bytes([code[18] ^ 1]) + code[19:]
                solver.add(selector(bad, start, inputs[0]) != expected)
                require(solver.check() == z.sat, "missed selector mutation")
                solver.reset()
            solver.add(actual != expected)
            require(solver.check() == z.unsat, name)
            if name == "pwm_top":
                bad = code.replace(bytes((1, 56)), bytes((2, 56)))
                solver.reset()
                solver.add(machine(bad, start, inputs) != expected)
                require(solver.check() == z.sat, "missed wrong modulo")
            if name == "wave_insert":
                old, src = inputs[:2]
                for shift in (0, 8):
                    keep = 65535 ^ (255 << shift)
                    for ctrl in (False, True):
                        mask = 0x0F0F if ctrl else 65535
                        result = machine(
                            code,
                            start,
                            [old, z.BitVecVal(mask & keep, 32), src << shift, inputs[3]],
                        )
                        solver.reset()
                        solver.add(z.ULE(src, 31 if ctrl else 87))
                        solver.add(
                            z.Or(
                                result & keep != old & (mask & keep),
                                z.LShR(result, shift) & 255 != src,
                            )
                        )
                        require(solver.check() == z.unsat, "adjacent selector or W1C damaged")
            checked.add(name)
    require(checked == set(TREES), "coverage")
    print(image, "MIR/Thumb equivalent for every u32 input, both lanes isolated:", sorted(checked))


for image in ("wave", "wave_all", "wave_small"):
    prove(image)
    require(len(compare(image)) == 8, "DMA decision coverage")
