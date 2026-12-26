# SPDX-License-Identifier: Apache-2.0
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "..")
from prove import check

source = Path("wave_policy.rt").read_text()
model = "".join(Path(p + ".rt").read_text() for p in ("resource", "dma_policy", "wave_model"))
os.chdir("..")
with tempfile.TemporaryDirectory() as directory:
    root = Path(directory)
    joined = root / "wave.rt"
    source += model
    joined.write_text(source)
    check(root, joined, False, "wave policies and lifecycle")
    for before, after, label in [
        ("ticks > 65536", "ticks > 65537", "period overflow"),
        ("width > dead", "width != dead", "deadtime exceeds phase"),
        ("== 30", "== 32", "reserved A source"),
        ("src > 1 { 0 }", "src > 2 { 0 }", "reserved B source"),
        ("active == 0", "active != 0", "early release"),
        ("links != 0", "links == 0", "live fanout"),
        ("if armed { 1 }", "if !armed { 1 }", "request before TCD"),
        ("dma_releasable(busy, 0)", "dma_releasable(0, 0)", "release during DMA"),
        ("*state = 2; 32768", "*state = 1; 32768", "fault not latched"),
    ]:
        if source.count(before) != 1:
            raise ValueError(label)
        joined.write_text(source.replace(before, after))
        check(root, joined, True, label)
