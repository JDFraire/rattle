# SPDX-License-Identifier: Apache-2.0
"""Use identical timer and registry adapters in every full-path comparison."""

import itertools
import json

from unicorn import UC_HOOK_CODE

from timer_test import OUT, Board, D, require

# isort: split
from dma_compare import measure

OPTS = ("O2", "O3", "Os")
edge = [0, 1, 2, 3, 4, 7, 8, 15, 65535, 65536, 65537, 0x80000000, 0xFFFFFFFF]
cases = {
    "timer_reload": [
        ((n, m), n - 1 if 1 < n <= m else 0) for n, m in itertools.product(edge, edge)
    ],
    "timer_edge": [((n,), n if n <= 3 else 0) for n in edge],
    "timer_hits": [((x, y, z), x & y & z) for x, y, z in itertools.product(edge, repeat=3)],
    "timer_merge": [
        ((x, y), x | y | (8 if x & y else 0)) for x, y in itertools.product(range(16), repeat=2)
    ],
    "timer_next": [
        ((x, y), 3 if x == 2 and y else x) for x, y in itertools.product(edge, repeat=2)
    ],
    "timer_release": [((x,), int(not x)) for x in edge],
}


def cycles(image):
    d = Board(image)
    counts = []
    d.u.hook_add(UC_HOOK_CODE, lambda u, a, *_: counts.append(a))
    results = {}
    for name, p, fn, value, prio in [
        ("pit", 0, "timer_start", 2, 64),
        ("gpt", 4, "timer_start", 65536, 64),
        ("quad", 6, "timer_start", 65536, 64),
        ("pit_once", 3, "timer_once", 1234, 64),
        ("capture", 22, "timer_start", 1, 64),
        ("pwm", 23, "timer_pwm", 1000, 25),
        ("invalid", 6, "timer_start", 65537, 128),
    ]:
        counts.clear()
        k = d.op("resource_claim", p)
        began = d.op(fn, p, k, value, prio)
        require(began == int(name != "invalid"), name)
        if began:
            d.inject(p)
            d.op("timer_irq" + D[p][4][-1])
            require(
                d.op("timer_events", p, k) == (2 if name == "capture" else 1)
                and d.op("timer_stop", p, k) == 1,
                name,
            )
        require(d.op("resource_release", p, k) == 1, name)
        results[name] = len(counts)
    return results


if __name__ == "__main__":
    scalar = {}
    for name, tests in cases.items():
        ours, stats = measure(OUT / "timers.elf", name, tests)
        refs = [measure(OUT / f"timer_{o}.o", name, tests) for o in OPTS]
        best = list(map(min, zip(*(c[0] for c in refs))))
        size = min(c[1]["text_bytes"] for c in refs)
        scalar[name] = {
            "cases": len(tests),
            "wins": sum(a < b for a, b in zip(ours, best)),
            "bytes": stats["text_bytes"],
            "cpp_bytes": size,
            "max_delta": max(a - b for a, b in zip(ours, best)),
        }
    runs = cycles("timers")
    controls = [cycles("timer_" + o) for o in OPTS]
    full = {
        key: {"rattle": v, "cpp_best": min(s[key] for s in controls)} for key, v in runs.items()
    }
    text = json.dumps({"decisions": scalar, "lifecycle": full}, indent=2) + "\n"
    print(text)
    require(
        all(v["max_delta"] <= 0 and v["bytes"] <= v["cpp_bytes"] for v in scalar.values()),
        "decision regression",
    )
    require(all(v["rattle"] <= v["cpp_best"] for v in full.values()), "cycle regression")
    require(scalar["timer_merge"]["wins"] == len(cases["timer_merge"]), "lost event merge gain")
    for name in ("timer_merge", "timer_release"):
        require(scalar[name]["bytes"] < scalar[name]["cpp_bytes"], "lost size gain")
    require(
        all(v["rattle"] < v["cpp_best"] for k, v in full.items() if k != "invalid"),
        "lost lifecycle gain",
    )
    (OUT / "timer_compare.json").write_text(text)
