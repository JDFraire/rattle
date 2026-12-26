# SPDX-License-Identifier: Apache-2.0
"""Hold the adapter, registry, requests and memory model fixed. Swap DMA policies."""

import json

from unicorn import UC_HOOK_CODE

from dma_stream_test import Memory, retire
from dma_test import BUF, END, OUT, Device, require


def cycle(image, cached, stream):
    d = Device(image_name=image)
    u, op = d.u, d.call
    memory = Memory(u, cached)
    count = []
    u.hook_add(UC_HOOK_CODE, lambda cpu, a, *args: count.append(a))
    profile, n = (32, 1) if stream else (0, 0)
    k = op("resource_claim", profile)
    args = profile, k, n
    require(k, "lease")
    address = op("dma_buffer", *args, 1)
    block = bytes(range(256))
    if stream:
        require(op("dma_stream", *args) == 1, "stream")
        for i in range(2):
            retire(memory, n, block)
            addr = op("dma_take", *args)
            require(addr == address + 256 * i and bytes(u.mem_read(addr, 256)) == block, "RX")
            require(op("dma_submit", *args, addr) == 1, "submit")
    else:
        src = op("dma_buffer", *args, 0)
        require(src == BUF, "source")
        u.mem_write(src, block * 2)
        require(op("dma_start", *args, 512) == 1, "start")
        if cached:
            memory.store(address, memory.load(src, 512))
        d.transfer(n)
        require(op("dma_poll", *args) == 2, "completion")
    require(op("dma_stop", *args) == 1 and bytes(u.mem_read(address, 512)) == block * 2, "drain")
    require(op("resource_release", profile, k) == 1, "release")
    return len(count), END - d.low


if __name__ == "__main__":
    result = {}
    for stream in (False, True):
        for cached in (False, True):
            key = ("rx_two_banks" if stream else "copy_512") + (
                "_cached" if cached else "_uncached"
            )
            actual, stack = cycle("dma", cached, stream)
            controls = {o: cycle("control_" + o, cached, stream)[0] for o in ("O2", "O3", "Os")}
            result[key] = {
                "instructions": actual,
                "observed_stack": stack,
                "cpp_policies": controls,
            }
            require(actual <= min(controls.values()), (key, actual, controls))
    text = json.dumps(result, indent=2) + "\n"
    print(text)
    (OUT / "dma_cycle.json").write_text(text)
