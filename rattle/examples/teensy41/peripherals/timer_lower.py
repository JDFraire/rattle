# SPDX-License-Identifier: Apache-2.0
"""Exact, total timer decisions. A changed MIR shape uses the ordinary emitter."""

TREES = {
    "timer_reload": (
        2,
        ("if", (">", "a", "b"), 0, ("if", (">", "a", 1), ("-", "a", 1), 0)),
        [
            "cmp r0, #1",
            "bls 1f",
            "cmp r0, r1",
            "bhi 1f",
            "subs r0, #1",
            "bx lr",
            "1: movs r0, #0",
            "bx lr",
        ],
    ),
    "timer_edge": (
        1,
        ("if", (">", "a", 3), 0, "a"),
        ["cmp r0, #3", "bls 1f", "movs r0, #0", "1: bx lr"],
    ),
    "timer_hits": (3, ("&", ("&", "a", "b"), "c"), ["ands r0, r1", "ands r0, r2", "bx lr"]),
    "timer_merge": (
        2,
        ("if", ("!=", ("&", "a", "b"), 0), ("|", ("|", "a", "b"), 8), ("|", "a", "b")),
        ["tst r0, r1", "beq 1f", "orr r0, #8", "1: orrs r0, r1", "bx lr"],
    ),
    "timer_next": (
        2,
        ("if", ("!=", "a", 2), "a", ("if", ("==", "b", 0), "a", 3)),
        ["cmp r0, #2", "bne 1f", "cbz r1, 1f", "movs r0, #3", "1: bx lr"],
    ),
    "timer_release": (1, ("if", ("==", "a", 0), 1, 0), ["rsbs r1, r0, #0", "adcs r0, r1", "bx lr"]),
}
