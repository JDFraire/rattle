# SPDX-License-Identifier: Apache-2.0
"""Match exact MIR expressions before substituting pure Thumb leaves."""

from timer_lower import TREES as TIMER


def selector(last, holes):
    values = [0 if i in holes else i for i in range(last + 1)]
    return [
        f"cmp r0,#{last}",
        "bhi 1f",
        "adr r1,2f",
        "ldrb r0,[r1,r0]",
        "bx lr",
        "1: movs r0,#0",
        "bx lr",
        ".balign 4",
        "2: .byte " + ",".join(map(str, values)),
    ]


TREES = {
    "pwm_top": (
        1,
        ("if", (">", "a", 65536), 0, ("if", (">", "a", 1), ("-", "a", 1), 0)),
        ["subs r0,#1", "lsrs r1,r0,#16", "beq 1f", "movs r0,#0", "1: bx lr"],
    ),
    "pwm_span": (
        2,
        ("if", (">", "b", 2047), 0, ("if", (">", "a", "b"), "a", 0)),
        ["lsrs r2,r1,#11", "bne 1f", "cmp r0,r1", "bhi 2f", "1: movs r0,#0", "2: bx lr"],
    ),
    "xbar_a": (
        1,
        ("if", (">", "a", 87), 0, ("if", ("==", "a", 30), 0, ("if", ("==", "a", 31), 0, "a"))),
        selector(87, {30, 31}),
    ),
    "xbar_b": (
        1,
        (
            "if",
            (">", "a", 57),
            0,
            (
                "if",
                (">", "a", 5),
                ("if", ("==", "a", 10), 0, ("if", ("==", "a", 11), 0, "a")),
                ("if", (">", "a", 1), 0, "a"),
            ),
        ),
        selector(57, {2, 3, 4, 5, 10, 11}),
    ),
    "wave_insert": (3, ("|", ("&", "a", "b"), "c"), ["ands r0,r1", "orrs r0,r2", "bx lr"]),
    "wave_hits": TIMER["timer_hits"],
    "wave_idle": TIMER["timer_release"],
}

# Compact build keeps both selectors in registers only. Measure both tradeoffs.
SMALL = dict(TREES)
SMALL["xbar_a"] = (
    *TREES["xbar_a"][:2],
    ["cmp r0,#87", "bhi 1f", "lsrs r1,r0,#1", "cmp r1,#15", "bne 2f", "1: movs r0,#0", "2: bx lr"],
)
SMALL["xbar_b"] = (
    *TREES["xbar_b"][:2],
    [
        "cmp r0,#57",
        "bhi 1f",
        "subs r1,r0,#2",
        "cmp r1,#3",
        "bls 1f",
        "lsrs r1,r0,#1",
        "cmp r1,#5",
        "bne 2f",
        "1: movs r0,#0",
        "2: bx lr",
    ],
)
