# SPDX-License-Identifier: Apache-2.0
"""Check each linked timer decision against its own Rattle MIR."""

from pathlib import Path

import z3 as z
from elftools.elf.elffile import ELFFile

from catalog import OUT
from dma_equivalence import machine, reference
from native import BUS, parse, require, unpack
from timer_lower import TREES

prefix = OUT / "timer_policy"
require(
    prefix.with_suffix(".rt").read_text()
    == Path("bus.rt").read_text() + "\n" + Path("timer_policy.rt").read_text(),
    "stale timer source",
)
items, _ = unpack(prefix.with_suffix(".rtm").read_bytes())
inputs = z.BitVecs("r0 r1 r2 r3", 32)
checked = set()
with (OUT / "timers.elf").open("rb") as file:
    elf = ELFFile(file)
    for _, name, data in items:
        if name in BUS:
            continue
        (sym,) = elf.get_section_by_name(".symtab").get_symbol_by_name(name)
        section = elf.get_section(sym["st_shndx"])
        start = sym["st_value"] & ~1
        offset = start - section["sh_addr"]
        code = section.data()[offset : offset + sym["st_size"]]
        expected = reference(parse(data), inputs)
        # The sole strict subtraction is guarded by ticks > 1, proved in Rattle.
        solver = z.Solver()
        solver.add(machine(code, start, inputs) != expected)
        require(solver.check() == z.unsat, name)
        if name == "timer_reload":
            bad = code.replace(bytes((1, 56)), bytes((2, 56)))
            solver.reset()
            solver.add(machine(bad, start, inputs) != expected)
            require(solver.check() == z.sat, "missed off-by-one")
        checked.add(name)
require(checked == set(TREES), "coverage")
print("MIR/Thumb equivalent for all u32 inputs:", sorted(checked))
