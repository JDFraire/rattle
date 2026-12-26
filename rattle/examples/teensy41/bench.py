# SPDX-License-Identifier: Apache-2.0
"""Benchmark full app rebuilds, reusing the identical core archive. Linux."""
from pathlib import Path
import json
import statistics
import subprocess
import time

OUT = Path('out')


def timed(*args):
    start = time.perf_counter_ns()
    subprocess.run(args, check=True)
    return round((time.perf_counter_ns() - start) / 1e6, 3)


def app(name):
    for ext in ('o', 'd', 'elf', 'elf.map', 'hex'):
        (OUT/f'{name}.{ext}').unlink(missing_ok=True)
    if name == 'rattle':
        for path in ['generated.h', 'blink.rtm']:
            (OUT/path).unlink(missing_ok=True)
    return timed('make', '-s', '-j1', 'out/'+name+'.hex')


if __name__ == '__main__':
    subprocess.run(['make', '-s', '-j6', 'core'], check=True)
    variants = ['cpp', 'rattle']
    times = {k: [] for k in variants}
    for i in range(11):
        for name in variants[::(-1 if i % 2 else 1)]:
            ms = app(name)
            if i:
                times[name].append(ms)
    subprocess.run(['python3', 'test.py'], check=True)
    # Include creation of the logic table and hashes; never reuse a proof of blink.
    times['proof'] = [timed('python3', 'prove.py') for _ in range(6)][1:]
    subprocess.run(['python3', 'prove.py', '--negative'], check=True)
    result = {k: dict(ms=v, median_ms=round(statistics.median(v), 3)) for k, v in times.items()}
    print(json.dumps(result, indent=2))
    (OUT/'bench.json').write_text(json.dumps(result, indent=2)+'\n')
