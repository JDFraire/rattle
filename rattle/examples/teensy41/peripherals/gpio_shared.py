# SPDX-License-Identifier: Apache-2.0
"""Build an image-wide table from a single pad plan, not one registry per client."""
import argparse
from pathlib import Path
import subprocess
from catalog import OUT, catalog, gates
from native import CROSS, build, mir, parse, require, unpack
from resources import board as profiles, policies, tables as resource_tables
from pac import accessors, assign, driver, gpio_driver

OPS = ('open', 'close', 'read', 'write', 'arm', 'disarm')


def hit_code(path):
    # Only inline the validated, pure MIR intersection. A different expression
    # needs a new lowering. The vector scope is already applied to r2.
    items, _ = unpack(path.read_bytes())
    data, = [data for _, name, data in items if name == 'gpio_hits']
    args, ret, _, body = parse(data)
    require(args == ['word']*4 and ret == 'word', 'dispatch ABI')
    terms = {('local', i): [i] for i in range(4)}
    for step in body[:-1]:
        require(step[0] == 'bin' and step[2] == 10, 'expected pure intersections')
        terms['local', step[1]] = terms[step[3]] + terms[step[4]]
    factors = terms[body[-1][1]]
    require(sorted(factors) == [0, 1, 2, 3], 'missing interrupt filter')
    return '\n'.join(f'    ands r0, r{i}' for i in factors if i not in (0, 3))


def client(name, source):
    build(OUT/name, source, set(), mir('gpio_api.rt', OUT/(name+'_api.rtm')), client=True)


def generate(name, pins, other, shared):
    regs, blocks, routes = catalog()
    plan = assign(routes, [], pins, [], other, shared)[:len(pins)]
    require({0, 2, 13} <= set(pins), 'the demo uses 0, 2 and 13')
    bus = mir('bus.rt', OUT/(name+'_bus.rtm'))
    clocks = gates(regs)
    entries = dict(accessors(regs))
    policy = Path('gpio_policy.rt').read_text()
    owner = OUT/(name+'_owner')
    build(owner, Path('gpio_owner.rt').read_text(), set(), bus)
    client(name+'_app', Path('gpio_demo.rt').read_text())
    objects = [policies(name, bus), owner.with_suffix('.o'), OUT/(name+'_app.o')]
    tables = ['.section .rodata.routes,"a"', '.balign 4', 'pin_table:']
    available = {r[0]: r for r in plan}
    reverse = [[255]*32 for _ in range(4)]
    for pin in range(55):
        tables.append(f'.word routes_{pin}' if pin in available else '.word 0')
    for pin in sorted(available):
        tables.append(f'routes_{pin}:')
        route = available[pin]
        group, bit = int(route[2][4]), int(route[2][-2:])
        require(reverse[group-1][bit] == 255, 'duplicate pad')
        reverse[group-1][bit] = pin
        for fast in (False, True):
            bank = group + 5*int(fast)
            desc = blocks[f'GPIO{bank}']
            vector = 157 if fast else 80+2*(group-1)+bit//16
            require(vector in [irq for _, irq in desc['interrupts']], 'IRQ mismatch')
            path = OUT/f'{name}_p{pin}_{bank}'
            prefix = path.name+'_'
            driver(path, policy+gpio_driver(route, fast, clocks), entries, bus, clocks)
            obj = path.with_suffix('.o')
            subprocess.run([CROSS+'objcopy', '--prefix-symbols='+prefix, obj], check=True)
            objects.append(obj)
            functions = [f'{prefix}pin{pin}_{op}' for op in OPS]
            other_bank = blocks[f'GPIO{group if fast else group+5}']['base']
            fields = [vector, 1 << bit, group-1+4*int(fast), group, desc['base'], other_bank]
            tables.append('.word '+', '.join(functions+list(map(str, fields))))
    numbers = ['pin_numbers:'] + ['.byte '+', '.join(map(str, row)) for row in reverse]
    tables.append('bank_bases:')
    for n in (1, 2, 3, 4, 6, 7, 8, 9):
        tables.append('.word '+str(blocks[f'GPIO{n}']['base']))
    bundles = profiles()
    if name == 'gpio_all':
        from resources import probes
        bundles += probes()
    registry = resource_tables(regs, blocks, routes, bundles, plan, shared, other)
    src = OUT/(name+'_boot.s')
    template = Path('gpio_manager.s').read_text()
    handler = template.replace('@hits@', hit_code(owner.with_suffix('.rtm')))
    handler = handler.replace('@pin_numbers@', '\n'.join(numbers))
    src.write_text(handler+'\n'+'\n'.join(tables)+'\n'+registry+Path('resources.s').read_text())
    boot = src.with_suffix('.o')
    flags = [CROSS+'as', '-mcpu=cortex-m7', '-mthumb']
    subprocess.run([*flags, '-o', boot, src], check=True)
    board = OUT/(name+'_board.o')
    subprocess.run([*flags, '--defsym', 'GPIO_SHARED=1', '-o', board, '../baremetal/board.s'], check=True)
    # Keep the public API even when this particular diagnostic uses only a subset.
    subprocess.run([CROSS+'ld', '--gc-sections', '-T', '../baremetal/flash.ld',
                    '-Map='+str(OUT/(name+'.map')), '-o', OUT/(name+'.elf'),
                    board, boot, *objects], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--pins', nargs='+', type=int, default=[0, 2, 3, 13])
    parser.add_argument('--route', action='append', default=[])
    parser.add_argument('--shared', action='store_true')
    parser.add_argument('--exhaustive', action='store_true')
    args = parser.parse_args()
    if args.exhaustive:
        generate('gpio_all', list(range(55)), args.route, True)
    else:
        generate('gpio_shared', args.pins, args.route, args.shared)
