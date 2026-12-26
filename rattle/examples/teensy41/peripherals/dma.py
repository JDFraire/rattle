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
# Request gates are part of the same lease as the corresponding FIFO.
# The SAI client enables and disables both directions with its clocks.
REQUESTS = {
    "adc": ("adc1_gc", "DMAEN", 1),
    "uart_tx": ("lpuart6_baud", "TDMAE", 23),
    "uart_rx": ("lpuart6_baud", "RDMAE", 21),
    "spi_tx": ("lpspi4_der", "TDDE", 0),
    "spi_rx": ("lpspi4_der", "RDDE", 1),
    "sai_tx": ("sai1_tcsr", "FRDE", 0),
    "sai_rx": ("sai1_rcsr", "FRDE", 0),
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
    for i, cmd in enumerate(("ceei", "seei")):
        check("dma0_" + cmd, BASE + 24 + i, 8)
    check("pit_mcr", 0x40084000, 32)
    for i in range(4):
        for off, field in ((0, "ldval"), (8, "tctrl"), (12, "tflg")):
            check(f"pit_timer_{i}_{field}", 0x40084100 + i * 16 + off, 32)
    require(gates(regs)["pit"] == ["ccm_ccgr1", 12288], "PIT clock")
    for kind, (reg, field, bit) in REQUESTS.items():
        r = regs[reg]
        require(
            r["block"] == FIFO[kind][1]
            and r["bits"] == 32
            and r["access"] == "read-write"
            and tuple(r["fields"][field][:3]) == (bit, 1, "read-write"),
            reg,
        )
    return 27 + len({v[0] for v in REQUESTS.values()}) + 32 * (len(FIELDS) + 1)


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
        profile("pair", (), dma=(2, 3), requests=("link", "target")),
        *(
            profile("pit" + str(n), ("PIT",), ("pit",), dma=(n,), requests=("pit",))
            for n in range(4)
        ),
    ]


XBAR_SOURCES = (30, 31, 94, 95)  # RT1062 table 4-3, XBARA1 outputs 0..3


def descriptor(regs, channel, kind):
    # Fixed memory buffers are per physical channel, not per client.
    src = ARENA + 1024 * channel
    dst = src + 512
    if kind == "xbar":
        require(channel in range(4), "XBAR request")
        return [channel, XBAR_SOURCES[channel], src, dst, 4, 0x202, 4, 0, 4, 128, 0, 8, 0]
    if kind in ("copy", "link", "target", "pit"):
        mode = ("copy", "pit", "link", "target").index(kind)
        if mode == 1:
            require(channel < 4, "PIT trigger")
            return [channel, 0, src, dst, 4, 0x202, 4, 0, 4, 128, 0, 8, mode]
        return [channel, 0, src, dst, 4, 0x202, 0, 0, 4, 1, 0, 0x328 if mode == 2 else 8, mode]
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
        0,
    ]


def engine(regs, profiles, irq, mixed=False):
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
        require(len(p.requests) == len(p.dma) and (mixed or p.dma), p.name)
        lines.append(".word dma_" + p.name + "_entries")
    bindings = {}
    for p in profiles:
        if set(p.requests) & {"link", "target"}:
            require(p.dma == (2, 3) and p.requests == ("link", "target"), "linked pair")
        if "pit" in p.requests:
            require("PIT" in p.blocks and "pit" in p.clocks, "timer ownership")
        lines.append("dma_" + p.name + "_entries:")
        for n, kind in zip(p.dma, p.requests):
            fields = descriptor(regs, n, kind)
            if kind in REQUESTS:
                reg, _, bit = REQUESTS[kind]
                clock = FIFO[kind][1].lower()
                require(clock in p.clocks, "request gate")
                ccgr, mask = gates(regs)[clock]
                fields[-1] = "gate_" + kind
                bindings[kind] = (regs[reg]["address"], 1 << bit, regs[ccgr]["address"], mask)
            lines.append(".word " + ", ".join(map(str, fields)))
        lines.append(".word 255")
    for kind, binding in bindings.items():
        lines.append("gate_" + kind + ": .word " + ", ".join(map(str, binding)))
    if irq:
        require(
            not any(set(p.irq) & set(range(17)) or "NVIC" in p.blocks for p in profiles),
            "DMA vectors reserved",
        )
        lines.append(".equ DMA_IRQ, 1")
    code = "\n".join(lines) + "\n" + Path("dma.s").read_text() + Path("dma_stream.s").read_text()
    return code + Path("dma_irq.s").read_text() + Path("dma_extra.s").read_text() if irq else code
