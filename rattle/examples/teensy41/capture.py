# SPDX-License-Identifier: Apache-2.0
"""Analyze a two-column pin-13 CSV: seconds,level. The first sample is not an edge."""
import csv
import json
import math
import statistics
import sys


def summarize(samples):
    edges = []
    last_t = last_v = None
    for row in samples:
        t, v = row
        t, v = float(t), int(v)
        if v not in (0, 1) or not math.isfinite(t) or (last_t is not None and t <= last_t):
            raise ValueError('expected increasing timestamps in seconds and levels 0/1')
        if last_v is not None and v != last_v:
            edges.append((t, v))
        last_t, last_v = t, v
    rises = [t for t, v in edges if v]
    if len(rises) < 3:
        raise ValueError('need at least three rising edges after the first sample')
    periods = [b-a for a, b in zip(rises, rises[1:])]
    mean = statistics.mean(periods)
    high = sum(b-a for (a, v), (b, _) in zip(edges, edges[1:])
               if v and rises[0] <= a < rises[-1])
    return dict(cycles=len(periods), frequency_hz=1/mean, mean_ms=mean*1000,
                duty_pct=100*high/(rises[-1]-rises[0]),
                peak_to_peak_us=1e6*(max(periods)-min(periods)),
                worst_abs_period_error_us=1e6*max(abs(p-1) for p in periods))


if __name__ == '__main__':
    with open(sys.argv[1], newline='', encoding='utf-8-sig') as f:
        rows = csv.reader(f)
        next(rows)
        print(json.dumps(summarize(rows), indent=2))
