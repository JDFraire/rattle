# SPDX-License-Identifier: Apache-2.0
"""Compile board profiles into a symmetric conflict graph and clock lists."""
from dataclasses import dataclass
from pathlib import Path
import re
import subprocess
import sys
from catalog import OUT, PADS, catalog, gates, reserve
from native import CROSS, build, mir, require


@dataclass(frozen=True)
class Profile:
    name: str
    blocks: tuple
    clocks: tuple = ()
    routes: tuple = ()
    dma: tuple = ()
    irq: tuple = ()
    roots: tuple = ()
    pads: tuple = ()
    uses: tuple = ()
    requests: tuple = ()
    timers: tuple = ()
    outputs: tuple = ()


def board(diagnostic=None):
    # IDs are indexes in this image. Standalone probes additionally use LED/GPT.
    led = ('B0_03',) if diagnostic in ('enet', 'i2s') else ()
    eth = ('B0_14', 'B0_15') + tuple(f'B1_{n:02}' for n in (*range(4, 12), 14, 15))
    timer = diagnostic == 'enet'
    profiles = [
        Profile('uart', ('LPUART6',), ('lpuart6',), ('0:LPUART6_RX', '1:LPUART6_TX'),
                roots=('uart',)),
        Profile('i2s', ('SAI1',), ('sai1',)+('gpio2',)*bool(led),
                ('7:SAI1_TX_DATA00', '8:SAI1_RX_DATA00', '20:SAI1_RX_SYNC',
                 '21:SAI1_RX_BCLK', '23:SAI1_MCLK'), (0, 1), roots=('pll4', 'sai1'),
                pads=led, uses=('GPIO2',)*bool(led)),
        Profile('enet', ('ENET',)+('GPT1',)*timer, ('enet', 'gpio2')+('gpt1', 'gpt1s')*timer,
                roots=('pll_enet',), pads=eth+led, uses=('GPIO2',)),
        Profile('spi', ('LPSPI4',), ('lpspi4',),
                ('10:LPSPI4_PCS0', '11:LPSPI4_SDO', '12:LPSPI4_SDI', '13:LPSPI4_SCK'),
                roots=('lpspi',)),
        Profile('i2c', ('LPI2C1',), ('lpi2c1',), ('18:LPI2C1_SDA', '19:LPI2C1_SCL'),
                roots=('lpi2c',)),
    ]
    return profiles if diagnostic is None else [next(p for p in profiles if p.name == diagnostic)]


def probes():
    # Alternative clients solely for the emulation image, without hardware setup.
    return [Profile('adc_dma', ('ADC1',), ('adc1',), dma=(1,)),
            Profile('dma_pair', (), dma=(0, 2)), Profile('dma_other', (), dma=(3,)),
            Profile('dma_all', ('DMA0',)), Profile('uart_alt', ('LPUART2',),
                    ('lpuart2',), roots=('uart',)),
            Profile('irq_a', (), irq=(42,)), Profile('irq_b', (), irq=(42,)),
            Profile('iomux', ('IOMUXC',)), Profile('bank', ('GPIO2',))]


def inventory(regs, blocks, routes, profiles, shared=False):
    """Exclusive keys conflict with any use. Shared parent blocks allow disjoint fields."""
    known = gates(regs)
    result = {}
    for p in profiles:
        require(re.fullmatch('[a-z][a-z0-9_]*', p.name) and p.name not in result, p.name)
        for items in (p.blocks, p.clocks, p.dma, p.irq, p.roots, p.pads, p.uses):
            require(len(items) == len(set(items)), ('duplicate', p.name))
        require(set(p.blocks+p.uses) <= blocks.keys(), ('unknown block', p.name))
        require(all(type(n) is int and 0 <= n < 32 for n in p.dma), 'DMA channel')
        require(all(type(n) is int and 0 <= n < 160 for n in p.irq), 'IRQ')
        require(set(p.clocks) <= known.keys(), ('unknown gate', p.name))
        require(set(p.roots) <= {'uart', 'pll4', 'sai1', 'pll_enet', 'lpspi', 'lpi2c'},
                ('unknown clock root', p.name))
        exclusive = set(p.blocks)
        users = set(p.uses)
        clocks = set(p.clocks)
        pads = set(p.pads)
        for _, pad, signal, _, _, daisy, _, _ in reserve(routes, p.routes, shared):
            require(pad not in pads, ('duplicate pad', pad))
            pads.add(pad)
            exclusive.add('signal:'+signal)
            if int(daisy, 0):
                exclusive.add('selector:'+str(int(daisy, 0)))
        for pad in pads:
            require('iomuxc_sw_mux_ctl_pad_gpio_'+pad.lower() in regs and pad == pad.upper(),
                    ('unknown pad', pad))
            require(shared or pad not in PADS[42:], ('SD or memory', pad))
            exclusive.add('pad:'+pad)
        if pads:
            users.update(('IOMUXC', 'IOMUXC_GPR'))
            clocks.update(('iomuxc', 'iomuxcgpr'))
        for block, channel in p.timers:
            require(block in ('PIT','TMR1','TMR2','TMR3','TMR4') and block in p.uses
                    and type(channel) is int and channel in range(4), 'timer channel')
            key = f'timer:{block}:{channel}'
            require(key not in exclusive, 'duplicate timer')
            exclusive.add(key)
        for block, index in p.outputs:
            limits = {'PWM1': 4, 'PWM2': 4, 'PWM3': 4, 'PWM4': 4,
                      'XBARA1': 131, 'XBARB2': 16, 'XBARB3': 16}
            require(block in p.uses and block in limits and type(index) is int
                    and index in range(limits[block])
                    and not (block == 'XBARA1' and index in (24, 25)), 'invalid output')
            key = f'output:{block}:{index}'
            require(key not in exclusive, 'duplicate output')
            exclusive.add(key)
        if p.dma:
            users.update(('DMA0', 'DMAMUX'))
            clocks.add('dma')
        if p.requests:
            from dma import FIFO, XBAR_SOURCES
            require(len(p.requests) == len(p.dma), 'missing DMA binding')
            for channel, request in zip(p.dma, p.requests):
                if request == 'xbar':
                    require(channel < 4 and ('XBARA1', channel) in p.outputs
                            and 'xbar1' in clocks, 'XBAR request binding')
                    exclusive.add('source:'+str(XBAR_SOURCES[channel]))
                    continue
                if request in ('copy', 'link', 'target', 'pit'):
                    continue
                require(request in FIFO and FIFO[request][1] in p.blocks, 'wrong DMA peripheral')
                key = 'source:'+str(FIFO[request][0])
                require(key not in exclusive, 'duplicate DMAMUX source')
                exclusive.add(key)
        if p.irq:
            users.add('NVIC')
        if clocks or p.roots:
            users.add('CCM')
        if p.roots:
            users.add('CCM_ANALOG')
        for kind, values in [('dma', p.dma), ('irq', p.irq), ('root', p.roots)]:
            exclusive.update(f'{kind}:{n}' for n in values)
        require(exclusive, ('no resource', p.name))
        result[p.name] = (exclusive, users, clocks)
    return result


def overlaps(left, right):
    x, a, _ = left
    y, b, _ = right
    return bool(x & (y | b) or y & a)


def tables(regs, blocks, routes, profiles, pins=(), shared=False, external=()):
    data = inventory(regs, blocks, routes, profiles, shared)
    reserved = inventory(regs, blocks, routes, [Profile('external', (), routes=tuple(external))],
                         shared)['external'] if external else None
    known = gates(regs)
    # Normalize aliases by their CCGR fields. Index zero is the IOMUXC pair.
    require(known['iomuxc'] == ['ccm_ccgr4', 12] and
            known['iomuxcgpr'] == ['ccm_ccgr4', 48], 'IOMUXC gate layout')
    fields = [('ccm_ccgr4', 60)]
    if pins:
        fields += [tuple(known[f'gpio{n}']) for n in range(1, 5)]

    def gate(name):
        pair = tuple(known[name])
        if name in ('iomuxc', 'iomuxcgpr'):
            return 0
        if pair not in fields:
            fields.append(pair)
        return fields.index(pair)

    def slot(i):
        return 'owners+'+str(i*4)

    # The GPIO dispatcher owns its vectors for the image lifetime.
    if pins:
        for x, _, _ in data.values():
            require('NVIC' not in x and all('irq:'+str(v) not in x for v in (*range(80,88),157)),
                    'reserved GPIO vector')
    pad_use = {}
    for pin, _, signal, *_ in pins:
        bank = int(signal[4])
        require(not reserved or 'pad:'+PADS[pin] not in reserved[0], 'reserved pad')
        pad_use[pin] = ({'pad:'+PADS[pin]}, {'IOMUXC','IOMUXC_GPR','CCM',
                         f'GPIO{bank}', f'GPIO{bank+5}'}, set())
    require(0 < len(data) <= 255, 'profile count')
    lines = [f'.equ PROFILE_COUNT, {len(data)}', '.section .rodata.resources,"a"',
             '.balign 4', 'profiles:']
    for i, name in enumerate(data):
        lines += [f'.equ PROFILE_{name}, {i}', f'.word {slot(i)}, peers_{i}, clocks_{i}']
    if pins:
        lines.append('gpio_peers:')
        lines.extend(f'.word peers_pin_{n}' if n in pad_use else '.word 0' for n in range(55))
    if reserved:
        lines.append('external_owner: .word 1')
    for i, entry in enumerate(data.values()):
        peers = [slot(j) for j, other in enumerate(data.values()) if i != j and overlaps(entry, other)]
        if reserved and overlaps(entry, reserved):
            peers.append('external_owner')
        peers += [f'slots+{n*16}' for n, other in pad_use.items() if overlaps(entry, other)]
        lines.append(f'peers_{i}: .word '+', '.join(peers+['0']))
    for n, entry in pad_use.items():
        peers = [slot(j) for j, other in enumerate(data.values()) if overlaps(entry, other)]
        lines.append(f'peers_pin_{n}: .word '+', '.join(peers+['0']))
    for i, (_, _, clocks) in enumerate(data.values()):
        ids = sorted({gate(c) for c in sorted(clocks)})
        lines.append(f'clocks_{i}: .byte '+', '.join(map(str,[len(ids), *ids])))
    require(len(fields) < 256, 'gate table overflow')
    lines.extend(['.balign 4', 'gate_table:'])
    for reg, mask in fields:
        lines.append(f".word {regs[reg]['address']}, {mask}")
    lines += ['.section .gpio_ram,"aw",%nobits', '.balign 4', 'last_ticket: .space 4',
              'owners: .space PROFILE_COUNT*4', f'gates: .space {len(fields)*8}', '.text']
    return '\n'.join(lines)+'\n'


def policies(name, bus):
    dst = OUT/(name+'_resource')
    build(dst, Path('resource.rt').read_text(), set(), bus)
    return dst.with_suffix('.o')


if __name__ == '__main__':
    name, = sys.argv[1:]
    args = catalog()
    managed = name in ('i2s','dma')
    if managed:
        from dma import engine, plans
        profiles = plans(name, Profile, board)
    else:
        profiles = board(name)
    plan = tables(*args, profiles)
    if managed:
        plan += engine(args[0], profiles, name == 'dma')
    src = OUT/(name+'_plan.s')
    src.write_text(plan+Path('resources.s').read_text())
    asm = src.with_suffix('.o')
    subprocess.run([CROSS+'as', '-mcpu=cortex-m7', '-mthumb', '-o', asm, src], check=True)
    bus = mir('bus.rt', OUT/(name+'_resource_bus.rtm'))
    objects = [policies(name, bus)]
    if managed:
        path = OUT/(name+'_dma_policy')
        build(path, Path('dma_policy.rt').read_text(), set(), bus, fold_dma=True)
        objects.append(path.with_suffix('.o'))
        if name == 'dma':
            path = OUT/'dma_shared_irq'
            build(path, Path('gpio_owner.rt').read_text(), set(), bus)
            objects.append(path.with_suffix('.o'))
        path = OUT/(name+'_dma_client')
        build(path, Path('dma_client.rt').read_text(), set(),
              mir('gpio_api.rt', OUT/(name+'_dma_api.rtm')), client=True)
        objects.append(path.with_suffix('.o'))
    subprocess.run([CROSS+'ld', '-r', '-o', OUT/(name+'_manager.o'), asm, *objects], check=True)
