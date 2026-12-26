# SPDX-License-Identifier: Apache-2.0
"""Compare the ten side-effect-free MIR decisions with their linked Thumb bytes.

This deliberately small semantics rejects memory, indirect control flow,
loops, unknown instructions and flags used outside the supported subset.
It does not cover the MMIO adapter or correctness of the CPU itself.
"""

from pathlib import Path

import capstone
import z3 as z
from elftools.elf.elffile import ELFFile

from catalog import OUT
from native import BUS, parse, require, unpack


def word(x):
    return z.BitVecVal(x, 32)


def reference(parsed, inputs):
    params, result, _, body = parsed
    require(result == "word" and body[-1] == ("return", ("local", len(params))), "scalar return")

    def block(seq, env):
        def get(a):
            if a[0] == "local":
                return env[a[1]]
            require(a[0] == "word", "literal")
            return word(a[1])

        for i, (op, dst, *rest) in enumerate(seq):
            if op == "if":
                require(i == len(seq) - 1, "trailing code")
                return z.If(get(dst), block(rest[0], env.copy()), block(rest[1], env.copy()))
            if op == "bin":
                code, l, r = rest
                a, b = get(l), get(r)
                env[dst] = {1: a - b, 10: a & b, 11: a | b, 21: a == b, 22: a != b, 25: z.UGT(a, b)}[code]
            elif op == "copy":
                env[dst] = get(rest[0])
            else:
                raise ValueError(op)
        return env[len(params)]

    return block(body[:-1], dict(enumerate(inputs[: len(params)])))


def machine(code, start, inputs):
    decoder = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
    ins = {i.address: i for i in decoder.disasm(code, start)}
    require(sum(i.size for i in ins.values()) == len(code), "decode")

    def run(pc, r, zero, carry, negative, visited, conditional=()):
        require(pc not in visited and pc in ins, "bad path")
        visited = visited | {pc}
        inst = ins[pc]
        op = inst.mnemonic.removesuffix(".w")
        args = inst.op_str.split(", ")
        dst = args[0]
        nxt = pc + inst.size

        def value(token):
            return word(int(token[1:], 0)) if token.startswith("#") else r[token]

        if op == "bx":
            require(args == ["lr"] and not conditional, "return")
            return r["r0"]
        if op in ("cbz", "bne", "beq", "bhi", "bls", "bpl"):
            require(not conditional, "branch in IT")
            if op == "cbz":
                test = value(dst) == 0
            elif op == "bpl":
                test = z.Not(negative)
            elif op == "bls":
                test = z.Or(z.Not(carry), zero)
            elif op == "bhi":
                test = z.And(carry, z.Not(zero))
            else:
                test = zero if op == "beq" else z.Not(zero)
            return z.If(
                test,
                run(int(args[-1][1:], 0), r.copy(), zero, carry, negative, visited),
                run(nxt, r.copy(), zero, carry, negative, visited),
            )
        if op == "ite":
            require(not conditional and dst in ("eq", "lo"), "IT")
            conditional = ("eq", "ne") if dst == "eq" else ("lo", "hs")
        elif op in ("cmp", "tst"):
            require(not conditional, "flags")
            a, b = map(value, args)
            zero = a == b if op == "cmp" else (a & b) == 0
            carry = z.UGE(a, b) if op == "cmp" else None
            negative = None
        else:
            require(dst in r, "nonvolatile register")
            pred = True
            if conditional:
                suffix, *conditional = conditional
                require(op in ("mov" + suffix, "orr" + suffix), "conditional instruction")
                pred = {
                    "eq": lambda: zero,
                    "ne": lambda: z.Not(zero),
                    "lo": lambda: z.Not(carry),
                    "hs": lambda: carry,
                }[suffix]()
                op = op[:-2]
            b = value(args[-1])
            a = value(args[-2])
            if op in ("mov", "movw", "movs"):
                out = b
            elif op in ("and", "ands"):
                out = a & b
            elif op in ("orr", "orrs"):
                out = a | b
            elif op == "ubfx":
                out = z.LShR(value(args[1]), a) & ((word(1) << b) - 1)
            elif op == "lsrs":
                out = z.LShR(a, b)
            elif op == "lsls":
                out = a << b
            elif op == "subs":
                out = a - b
            elif op == "rsbs":
                out = b - a
                carry = z.UGE(b, a)
            elif op == "sbc":
                out = a - b - z.If(carry, word(0), word(1))
            elif op == "adcs":
                out = a + b + z.If(carry, word(1), word(0))
            else:
                raise ValueError(op)
            if op.endswith("s"):
                zero, negative = out == 0, out < 0
                if op != "rsbs":
                    carry = None
            r[dst] = z.If(pred, out, r[dst])
        return run(nxt, r, zero, carry, negative, visited, conditional)

    return run(start, {f"r{i}": x for i, x in enumerate(inputs)}, None, None, None, set())


def compare(image):
    driver = "wave" if image.startswith("wave") else "dma" if image.startswith("dma") else "i2s"
    prefix = OUT / (driver + "_dma_policy")
    require(
        prefix.with_suffix(".rt").read_text()
        == Path("bus.rt").read_text() + "\n" + Path("dma_policy.rt").read_text(),
        "stale source",
    )
    items, _ = unpack(prefix.with_suffix(".rtm").read_bytes())
    inputs = z.BitVecs("r0 r1 r2 r3", 32)
    checked = set()
    with (OUT / (image + ".elf")).open("rb") as file:
        elf = ELFFile(file)
        for _, name, data in items:
            if name in BUS:
                continue
            symbols = elf.get_section_by_name(".symtab").get_symbol_by_name(name)
            if not symbols:
                require(image != "dma" and name in {"dma_trigger", "dma_hits"}, name)
                continue
            (sym,) = symbols
            section = elf.get_section(sym["st_shndx"])
            start = sym["st_value"] & ~1
            offset = start - section["sh_addr"]
            code = section.data()[offset : offset + sym["st_size"]]
            expected = reference(parse(data), inputs)
            solver = z.Solver()
            solver.add(machine(code, start, inputs) != expected)
            require(solver.check() == z.unsat, (image, name, "MIR and Thumb differ"))
            if name == "dma_result":
                # A one-byte mutation must introduce a real counterexample.
                bad = code.replace(bytes([3, 32]), bytes([1, 32]))
                solver.reset()
                solver.add(machine(bad, start, inputs) != expected)
                require(solver.check() == z.sat, "missed wrong status")
            checked.add(name)
    print(image, len(checked), "MIR/Thumb decisions equivalent for every u32 input")
    return checked


if __name__ == "__main__":
    all_names = compare("dma")
    require(compare("dma_cached") == all_names, "cached policy coverage")
    require(len(all_names) == 10, "policy coverage")
    for image in ("i2s44100", "i2s48000", "stream44100", "stream48000"):
        require(compare(image) == all_names - {"dma_trigger", "dma_hits"}, image)
