# SPDX-License-Identifier: Apache-2.0
"""Specialize only these exact pure decision trees, after ordinary MIR validation."""

# Expressions use argument letters. Absent/mismatched shapes keep the generic emitter.
TREES = {
    "dma_permit": (
        4,
        (
            "if",
            ("==", "a", 0),
            0,
            ("if", ("!=", "a", "b"), 0, ("if", (">", "c", 31), 0, ("if", ("!=", "c", "d"), 0, 1))),
        ),
        [
            "cbz r0, 1f",
            "cmp r0, r1",
            "bne 1f",
            "cmp r2, r3",
            "bne 1f",
            "cmp r2, #32",
            "sbc r0, r0, r0",
            "rsbs r0, r0, #0",
            "bx lr",
            "1: movs r0, #0",
            "bx lr",
        ],
    ),
    "dma_cache_ok": (
        3,
        (
            "if",
            ("!=", ("&", "b", 192), 192),
            0,
            (
                "if",
                ("==", ("&", "a", 65536), 0),
                1,
                ("if", ("==", ("&", "c", 983040), 196608), 2, 0),
            ),
        ),
        [
            "and r1, #192",
            "cmp r1, #192",
            "bne 1f",
            "lsls r0, #15",
            "bpl 2f",
            "ubfx r2, r2, #16, #4",
            "cmp r2, #3",
            "bne 1f",
            "movs r0, #2",
            "bx lr",
            "1: movs r0, #0",
            "bx lr",
            "2: movs r0, #1",
            "bx lr",
        ],
    ),
    "dma_bank": (
        4,
        (
            "if",
            ("!=", ("&", "c", "d"), 0),
            0,
            (
                "if",
                ("!=", ("&", "b", 184), 8),
                0,
                (
                    "if",
                    ("==", "a", 1),
                    ("if", ("==", ("&", "b", 7936), 256), 1, 0),
                    ("if", ("==", "a", 2), ("if", ("==", ("&", "b", 7936), 0), 2, 0), 0),
                ),
            ),
        ),
        [
            "tst r2, r3",
            "bne 1f",
            "movw r2, #8120",
            "ands r1, r2",
            "cmp r0, #1",
            "beq 2f",
            "cmp r0, #2",
            "bne 1f",
            "cmp r1, #8",
            "beq 3f",
            "1: movs r0, #0",
            "bx lr",
            "2: cmp r1, #264",
            "bne 1b",
            "3: bx lr",
        ],
    ),
    "dma_trigger": (
        1,
        ("if", (">", "a", 3), 0, 3758096384),
        ["cmp r0, #4", "sbc r0, r0, r0", "lsls r0, #29", "bx lr"],
    ),
    "dma_hits": (3, ("&", ("&", "a", "b"), "c"), ["ands r0, r1", "ands r0, r2", "bx lr"]),
    "dma_releasable": (
        2,
        ("if", ("!=", "a", 0), 0, ("if", ("!=", "b", 0), 0, 1)),
        ["orrs r0, r1", "rsbs r1, r0, #0", "adcs r0, r1", "bx lr"],
    ),
    "dma_result": (
        3,
        ("if", ("!=", ("&", "b", "c"), 0), 3, ("if", ("==", ("&", "a", 193), 128), 2, 1)),
        [
            "tst r1, r2",
            "bne 1f",
            "and r0, r0, #193",
            "cmp r0, #128",
            "ite eq",
            "moveq r0, #2",
            "movne r0, #1",
            "bx lr",
            "1: movs r0, #3",
            "bx lr",
        ],
    ),
    "dma_quiet": (
        4,
        (
            "if",
            ("!=", ("&", "a", 65), 0),
            0,
            ("if", ("!=", ("&", "b", "c"), 0), 0, ("if", ("!=", "d", 0), 0, 1)),
        ),
        # x + (-x) is zero modulo 2^32. The incoming carry is 1 exactly for x=0.
        [
            "ands r1, r2",
            "orrs r1, r3",
            "and r0, r0, #65",
            "orrs r0, r1",
            "rsbs r1, r0, #0",
            "adcs r0, r1",
            "bx lr",
        ],
    ),
    "dma_route": (
        1,
        ("if", ("==", "a", 0), 0, ("if", (">", "a", 127), 0, ("|", 2147483648, "a"))),
        [
            "cbz r0, 1f",
            "cmp r0, #128",
            "ite lo",
            "orrlo r0, r0, #0x80000000",
            "movhs r0, #0",
            "1: bx lr",
        ],
    ),
    "dma_length": (
        2,
        (
            "if",
            (">", "a", 512),
            0,
            (
                "if",
                ("!=", ("&", "a", 3), 0),
                0,
                ("if", ("==", "b", 0), "a", ("if", ("==", "a", 512), 512, 0)),
            ),
        ),
        [
            "cmp r0, #512",
            "bhi 1f",
            "lsls r2, r0, #30",
            "bne 1f",
            "cbz r1, 2f",
            "cmp r0, #512",
            "beq 2f",
            "1: movs r0, #0",
            "2: bx lr",
        ],
    ),
}


def specialize(name, fn, fallback, trees=TREES):
    if name not in trees:
        return fallback
    count, expected, code = trees[name]
    params, ret, _, body = fn
    if params != ["word"] * count or ret != "word" or body[-1] != ("return", ("local", count)):
        return fallback

    def expression(seq, env):
        def arg(a):
            if a[0] == "local":
                return env[a[1]]
            if a[0] == "word":
                return a[1]
            raise ValueError

        for i, (op, dst, *args) in enumerate(seq):
            if op == "if" and i == len(seq) - 1:
                return ("if", arg(dst), *(expression(branch, env.copy()) for branch in args))
            if op == "bin":
                symbol = {1: "-", 10: "&", 11: "|", 21: "==", 22: "!=", 25: ">"}[args[0]]
                env[dst] = (symbol, arg(args[1]), arg(args[2]))
            elif op == "copy":
                env[dst] = arg(args[0])
            else:
                raise ValueError
        return env[count]

    try:
        actual = expression(body[:-1], dict(enumerate("abcd"[:count])))
    except (KeyError, ValueError):
        return fallback
    if actual != expected:
        return fallback
    return [
        f'.section .text.{name},"ax"',
        *([".balign 4"] if any(line.startswith("adr ") for line in code) else []),
        f".global {name}",
        ".thumb_func",
        name + ":",
        *code,
        f".size {name}, .-{name}",
    ]
