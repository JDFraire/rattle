# SPDX-License-Identifier: Apache-2.0
"""Compare equivalent decisions and full paths. Audit the PJRC pin baseline separately."""

import itertools
import json
import re
import sys
from pathlib import Path

from unicorn import UC_HOOK_CODE

from wave_test import OUT, PINS, SHARED, XF, Board, require

# isort: split
from dma_compare import measure
from timers import QT_PADS


def pin_reference(path):
    text = Path(path).read_text()
    section = text[text.index("const struct pwm_pin_info_struct pwm_pin_info") :]
    common, boards = section.split("#ifdef ARDUINO_TEENSY40", 1)
    extra = boards.split("#ifdef ARDUINO_TEENSY41", 1)[1].split("#endif", 1)[0]
    rows = re.findall(r"\{([012]),\s*M\((\d),\s*(\d)\),\s*(\d),\s*(\d)\}", common + extra)
    require(len(rows) == 55, len(rows))
    require({i for i, row in enumerate(rows) if row[0] == "1"} == PINS | SHARED, "PJRC PWM pins")
    quad = {i for i, row in enumerate(rows) if row[0] == "2"}
    require(quad <= set(QT_PADS) and len(quad) == 8, "PJRC TMR pins")
    for u, m, pads in json.loads((OUT / "wave_all.json").read_text()):
        if m in (1, 2, 3):
            pin, _, alt, _ = pads[0]
            require(
                list(map(int, rows[pin])) == [1, 1 + u // 4, u % 4, m % 3, alt],
                ("PJRC routing", pin),
            )
    return {"flexpwm": 27, "quad": len(quad), "combined": len(quad | PINS | SHARED)}


opts = ("O2", "O3", "Os")
edge = [
    0,
    1,
    2,
    3,
    7,
    8,
    10,
    11,
    12,
    30,
    31,
    32,
    57,
    58,
    87,
    88,
    2047,
    2048,
    65535,
    65536,
    65537,
    0x80000000,
    0xFFFFFFFF,
]
inputs = [*range(256), *edge[16:]]
tests = {
    "pwm_top": [((n,), n - 1 if 1 < n <= 65536 else 0) for n in inputs],
    "pwm_span": [
        ((w, d), w if d <= 2047 and w > d else 0) for w, d in itertools.product(edge, repeat=2)
    ],
    "xbar_a": [((n,), n if n <= 87 and n not in (30, 31) else 0) for n in inputs],
    "xbar_b": [((n,), n if n <= 57 and n not in (2, 3, 4, 5, 10, 11) else 0) for n in inputs],
    "wave_idle": [((n,), int(n == 0)) for n in edge],
    "wave_hits": [
        ((a, b, c), a & b & c)
        for a, b, c in itertools.product(edge, [0, 0x3000, 0xFFFF], [0, 0x3000, 0xFFFFFFFF])
    ],
    "wave_insert": [
        ((a, b, c), (a & b) | c)
        for a, b, c in itertools.product(
            edge, [0, 0xFF, 0xFF00, 0x0F00, 0xFF00FFFF], [0, 1, 40, 40 << 8]
        )
    ],
}


def paths(image):
    d = Board(image)
    instructions = []
    d.u.hook_add(UC_HOOK_CODE, lambda u, a, *_: instructions.append(a))
    op = d.op
    result = {}
    for name, p in [
        ("internal", XF),
        ("pair", next(i for i, r in enumerate(d.desc, XF) if r[1] == 4)),
        ("invalid", XF),
        ("trigger", XF),
        ("dma_cancel", XF),
    ]:
        instructions.clear()
        args = d.claim(p)
        config = (10 << 17) if name == "pair" else 0
        require(op("pwm_ack", *args) == 1, "ack")
        started = op("pwm_start", *args, config | 1000, 1000 if name == "invalid" else 250)
        require(started == int(name != "invalid"), name)
        if started:
            unit = d.desc[p - XF][0]
            if name == "trigger":
                x = d.claim(101)
                require(op("xbar_connect", *x, 40, 0) == 1, "adc")
            if name == "dma_cancel":
                x = d.claim(XF + len(d.desc))
                require(op("xbar_connect", *x, 40, 1) == 1, "DMA")
            d.reload(unit)
            require(op("pwm_events", *args) == 4096, "event")
            require(op("pwm_update", *args, config | 2000, 500) == 1, "update")
            if name == "trigger":
                d.close(*x)
            if name == "dma_cancel":
                require(op("xbar_stop", *x) == 1, "cancel")
                d.release(*x)
            d.close(*args)
        else:
            d.release(*args)
        result[name] = len(instructions)
    for name, p, src in [("edge", 1, 56), ("aoi", 129, 36), ("reserved", 0, 31)]:
        instructions.clear()
        args = d.claim(p)
        require(
            op("xbar_connect", *args, src, int(name == "edge")) == int(name != "reserved"), name
        )
        if name == "reserved":
            d.release(*args)
        else:
            d.close(*args)
        result[name] = len(instructions)
    return result


report = {"pjrc_pins": pin_reference(sys.argv[1]), "decisions": {}}
for name, samples in tests.items():
    ours, stats = measure(OUT / "wave.elf", name, samples)
    compact, small = measure(OUT / "wave_small.elf", name, samples)
    refs = [measure(OUT / f"wave_{opt}.o", name, samples) for opt in opts]
    delta = [a - min(b) for a, *b in zip(ours, *(v[0] for v in refs))]
    slow = [a - min(b) for a, *b in zip(compact, *(v[0] for v in refs))]
    report["decisions"][name] = {
        "compact_bytes": small["text_bytes"],
        "compact_max_delta": max(slow),
        "cases": len(delta),
        "wins": sum(v < 0 for v in delta),
        "max_delta": max(delta),
        "bytes": stats["text_bytes"],
        "cpp_bytes": min(v[1]["text_bytes"] for v in refs),
    }
runs = paths("wave")
small_runs = paths("wave_small")
refs = [paths("wave_" + opt) for opt in opts]
report["lifecycle"] = {
    k: {"rattle": v, "compact": small_runs[k], "cpp_best": min(r[k] for r in refs)}
    for k, v in runs.items()
}
text = json.dumps(report, indent=2) + "\n"
print(text)
for name, v in report["decisions"].items():
    require(v["max_delta"] <= 0 and v["compact_bytes"] <= v["cpp_bytes"], "decision regression")
    table = {"xbar_a": 88, "xbar_b": 58}.get(name, 0)
    require(
        v["bytes"] - table <= v["cpp_bytes"] and v["compact_max_delta"] <= (2 if table else 0),
        "code regression",
    )
    if table:
        require(v["wins"] > 0, "lost selector gain")
require(report["decisions"]["pwm_top"]["wins"] == len(tests["pwm_top"]), "lost modulo gain")
for case, v in report["lifecycle"].items():
    require(
        v["rattle"] <= v["cpp_best"] and (case == "reserved" or v["rattle"] < v["cpp_best"]),
        "cycle regression",
    )
(OUT / "wave_compare.json").write_text(text)
