# SPDX-License-Identifier: Apache-2.0
"""Compile immutable channel plans. Only the adapter may synthesize MMIO addresses."""

from dataclasses import replace
from pathlib import Path
from catalog import gates
from native import require

# RT1060RM rev 3, table 4-3. Source, block, FIFO, byte lane, beat size, receive.
FIFO = {
    "sai_tx": (20, "SAI1", "sai1_tdr_0", 2, 2, False),
    "sai_rx": (19, "SAI1", "sai1_rdr_0", 2, 2, True),
    "adc": (24, "ADC1", "adc1_r0", 0, 4, True),
    "uart_tx": (70, "LPUART6", "lpuart6_data", 0, 1, False),
    "uart_rx": (71, "LPUART6", "lpuart6_data", 0, 1, True),
    "spi_tx": (80, "LPSPI4", "lpspi4_tdr", 0, 4, False),
    "spi_rx": (79, "LPSPI4", "lpspi4_rdr", 0, 4, True),
}
BASE, TCD, MUX = 0x400E8000, 0x400E9000, 0x400EC000
ARENA = 0x20250000
FIELDS = [
    ("saddr", 0, 32),
    ("soff", 4, 16),
    ("attr", 6, 16),
    ("nbytes_mlno", 8, 32),
    ("slast", 12, 32),
    ("daddr", 16, 32),
    ("doff", 20, 16),
    ("citer_elinkno", 22, 16),
    ("dlastsga", 24, 32),
    ("csr", 28, 16),
    ("biter_elinkno", 30, 16),
]


def check_map(regs):
    def check(name, addr, bits, access="read-write"):
        r = regs[name]
        require((r["address"], r["bits"], r["access"]) == (addr, bits, access), name)

    for name, offset in [("cr", 0), ("erq", 12), ("eei", 20), ("int", 36), ("err", 44)]:
        check("dma0_" + name, BASE + offset, 32)
    check("dma0_hrs", BASE + 52, 32, "read-only")
    for n, key in enumerate(("cerq", "serq", "cdne", "ssrt", "cerr", "cint")):
        check("dma0_" + key, BASE + 26 + n, 8)
    for n in range(32):
        check(f"dmamux_chcfg_{n}", MUX + 4 * n, 32)
        for field, offset, bits in FIELDS:
            check(f"dma0_tcd_{n}_tcd_{field}", TCD + 32 * n + offset, bits)
    require(
        gates(regs)["dma"] == ["ccm_ccgr5", 192] and regs["ccm_ccgr5"]["address"] == 0x400FC07C,
        "DMA clock",
    )
    return 12 + 32 * (len(FIELDS) + 1)


def plans(name, profile, board):
    if name == "i2s":
        return [replace(board("i2s")[0], requests=("sai_tx", "sai_rx"))]
    require(name == "dma", "unsupported engine")
    uart, audio, _, spi, _ = board()
    return [profile("copy" + str(i), (), dma=(i,), requests=("copy",)) for i in range(32)] + [
        replace(audio, requests=("sai_tx", "sai_rx")),
        profile("adc", ("ADC1",), ("adc1",), dma=(31,), requests=("adc",)),
        replace(uart, dma=(14, 15), requests=("uart_tx", "uart_rx")),
        replace(spi, dma=(16, 17), requests=("spi_tx", "spi_rx")),
    ]


def descriptor(regs, channel, kind):
    # Fixed memory buffers are per physical channel, not per client.
    src = ARENA + 1024 * channel
    dst = src + 512
    if kind == "copy":
        return [channel, 0, src, dst, 4, 0x202, 0, 0, 4, 1, 0, 8]
    source, block, fifo, lane, beat, rx = FIFO[kind]
    reg = regs[fifo]
    require(
        reg["block"] == block
        and ("read" if rx else "write") in reg["access"]
        and lane + beat <= reg["bits"] // 8,
        kind,
    )
    port = reg["address"] + lane
    circular = kind == "sai_tx"
    if kind == "sai_rx":
        dst = 0x20260200
    if circular:
        src = 0x20260000
    attr = {1: 0, 2: 257, 4: 514}[beat]
    return [
        channel,
        source,
        port if rx else src,
        dst if rx else port,
        0 if rx else beat,
        attr,
        beat,
        -512 if circular else 0,
        beat if rx else 0,
        512 // beat,
        0,
        0 if circular else 8,
    ]


def engine(regs, profiles, irq):
    check_map(regs)
    lines = [
        ".equ DMA_MANAGED, 1",
        '.section .gpio_ram,"aw",%nobits',
        ".balign 4",
        "dma_busy: .space PROFILE_COUNT*4",
        '.section .rodata.dma,"a"',
        ".balign 4",
        "dma_plans:",
    ]
    for p in profiles:
        require(len(p.requests) == len(p.dma) and p.dma, p.name)
        lines.append(".word dma_" + p.name + "_entries")
    for p in profiles:
        lines.append("dma_" + p.name + "_entries:")
        for n, kind in zip(p.dma, p.requests):
            lines.append(".word " + ", ".join(map(str, descriptor(regs, n, kind))))
        lines.append(".word 255")
    if irq:
        require(
            not any(set(p.irq) & set(range(16)) or "NVIC" in p.blocks for p in profiles),
            "DMA vectors reserved",
        )
        lines.append(".equ DMA_IRQ, 1")
    code = "\n".join(lines) + "\n" + Path("dma.s").read_text()
    return code + Path("dma_irq.s").read_text() if irq else code
