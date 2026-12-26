# SPDX-License-Identifier: Apache-2.0
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "..")
from prove import check

source = Path("timer_policy.rt").read_text()
model = "".join(Path(p + ".rt").read_text() for p in ("resource", "gpio_owner", "timer_model"))
os.chdir("..")
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    joined = root / "timer.rt"
    source += model
    joined.write_text(source)
    check(root, joined, False, "timer policies and lifecycle")
    for before, after, label in [
        ("pending | 16", "16", "lost event on failed disarm"),
        ("ticks > limit", "ticks > 4294967295", "out of range timer"),
        ("edge > 3", "edge > 4", "reserved capture mode"),
        ("| 8 }", "| 0 }", "lost overrun"),
        ("hits == 0 { armed } else { 3 }", "hits == 0 { armed } else { 2 }", "repeating one-shot"),
        ("state == 0 { 1 } else { 0 }", "state == 0 { 1 } else { 1 }", "premature timer release"),
    ]:
        if source.count(before) != 1:
            raise ValueError(label)
        joined.write_text(source.replace(before, after))
        check(root, joined, True, label)
