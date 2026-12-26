# SPDX-License-Identifier: Apache-2.0
"""Emit only requested MMIO accessors. Exhaustive mode builds test objects only."""
import argparse
from pathlib import Path
import re
from catalog import catalog, gates, reserve, OUT
from native import build, mir


def accessors(regs):
    for name, reg in regs.items():
        bits, addr, access = reg['bits'], reg['address'], reg['access']
        if 'read' in access:
            key = 'read_'+name
            yield key, (f'pub unsafe fn {key}() -> u32 {{ unsafe {{ transfer(load{bits}({addr}), {bits}) }} }}',
                        ('load'+str(bits), addr))
        if 'write' in access:
            key = 'write_'+name
            yield key, (f'pub unsafe fn {key}(value: u32) {{ unsafe {{ store{bits}({addr}, transfer(value, {bits})) }} }}',
                        ('store'+str(bits), addr))


def compile_unit(dst, selected, extra, bus, fold_gpio=True):
    source = '\n'.join(src for src, _ in selected.values())+'\n'+extra
    build(dst, Path('policy.rt').read_text()+'\n'+source, {perm for _, perm in selected.values()}, bus, fold_gpio)


def samples(regs):
    fields = {}
    for name, reg in regs.items():
        if 'read' not in reg['access']:
            continue
        for field, (bit, width, mode, _) in reg.get('fields', {}).items():
            if 'read' not in mode:
                continue
            key = 'sample_'+name+'__'+field.lower()
            if key in fields or not re.fullmatch('[a-z0-9_]+', key) or width+bit > reg['bits']:
                raise ValueError(key)
            fields[key] = (name, ((1 << width)-1) << bit)
    return fields


def driver(dst, text, entries, bus, clocks=None, fields=None, requested=(), fold_gpio=True):
    for key in sorted(set(requested) | set(re.findall(r'\bsample_[a-z0-9_]+(?=\s*\()', text))):
        reg, mask = fields[key]
        text += f"""
pub unsafe fn {key}() -> u32 {{
    unsafe {{ keep_bits(read_{reg}(), {mask}) }}
}}
"""

    for key in sorted(set(re.findall(r'\benable_([a-z0-9_]+)(?=\s*\()', text))):
        reg, mask = clocks[key]
        text += f"""
pub unsafe fn enable_{key}() {{
    unsafe {{ write_{reg}(set_bits(read_{reg}(), {mask})); }}
}}
"""
    names = set(re.findall(r'\b(?:read|write)_[a-z0-9_]+(?=\s*\()', text))
    selected = {name: entries[name] for name in sorted(names)}
    compile_unit(dst, selected, text, bus, fold_gpio)


def route_driver(route, selectors):
    pin, pad, signal, mux, mode, daisy, sel, ctl = route
    key = f'route_{pin}_{signal.lower()}'
    pinreg = '_pad_gpio_'+pad.lower()
    select = f'write_{selectors[int(daisy,0)]}({sel});' if int(daisy,0) else ''
    return key, f"""
pub unsafe fn {key}(config: u32, input_on: u32) {{
    unsafe {{
        write_iomuxc_sw_pad_ctl{pinreg}(config);
        {select}
        write_iomuxc_sw_mux_ctl{pinreg}(mux_value({mode}, input_on));
    }}
}}
"""


def pin_driver(route):
    pin, pad, signal, *_ = route
    group, bit = re.fullmatch('GPIO([1-4])_IO([0-9]+)', signal).groups()
    port = int(group)
    ccgr, shift = [(1,26), (0,30), (2,26), (3,12)][port-1]
    mask = 1 << int(bit)
    keep = 0xffffffff ^ mask
    gpio, gpr = 'gpio'+group, 'iomuxc_gpr_gpr'+str(25+port)
    clock = 'ccm_ccgr'+str(ccgr)
    mux = 'iomuxc_sw_mux_ctl_pad_gpio_'+pad.lower()
    ctl = 'iomuxc_sw_pad_ctl_pad_gpio_'+pad.lower()
    code = ''
    for mode in ['input', 'output']:
        direction = f'| {mask}' if mode == 'output' else f'& {keep}'
        clear = f'write_{gpio}_dr_clear({mask});' if mode == 'output' else ''
        code += f"""
pub unsafe fn pin{pin}_{mode}() {{
    unsafe {{
        write_{clock}(read_{clock}() | {3 << shift});
        write_ccm_ccgr4(read_ccm_ccgr4() | 60);
        {clear}
        write_{gpio}_gdir(read_{gpio}_gdir() {direction});
        write_{gpr}(read_{gpr}() & {keep});
        write_{ctl}({48 if mode == 'output' else 0});
        write_{mux}(5);
    }}
}}
"""
    return code + f"""
pub unsafe fn pin{pin}_sample() -> u32 {{ unsafe {{ keep_bits(read_{gpio}_psr(), {mask}) }} }}
pub unsafe fn pin{pin}_high() {{ unsafe {{ write_{gpio}_dr_set({mask}); }} }}
pub unsafe fn pin{pin}_low() {{ unsafe {{ write_{gpio}_dr_clear({mask}); }} }}
"""


def gpio(routes, pin, shared=False):
    matches = [r for r in routes if r[0] == pin and re.fullmatch('GPIO[1-4]_IO[0-9]+', r[2])]
    if len(matches) != 1:
        raise ValueError(('GPIO', pin))
    return reserve(routes, [f'{pin}:{matches[0][2]}'], shared)[0]


def gpio_driver(route, fast, clocks):
    pin, pad, signal, _, mode, daisy, *_ = route
    group, bit = map(int, re.fullmatch('GPIO([1-4])_IO([0-9]+)', signal).groups())
    if not 0 <= bit < 32 or int(mode, 0) != 5 or int(daisy, 0):
        raise ValueError(route)
    bank = f'gpio{group + (5 if fast else 0)}'
    check, enable = '1', ''
    if not fast:
        reg, gate = clocks[bank]
        check = f'if (read_{reg}() & {gate}) == {gate} {{ 1 }} else {{ 0 }}'
        enable = f'enable_{bank}();'
    mask = 1 << bit
    shift = (bit % 16) * 2
    values = dict(pin=f'pin{pin}', bank=bank, gpr=f'iomuxc_gpr_gpr{25+group}',
                  pad='iomuxc_sw_pad_ctl_pad_gpio_'+pad.lower(),
                  mux='iomuxc_sw_mux_ctl_pad_gpio_'+pad.lower(),
                  mask=mask, keep=0xffffffff ^ mask, select=mask if fast else 0,
                  icr=f'{bank}_icr{1+bit//16}', retain=0xffffffff ^ (3 << shift),
                  rise=2 << shift, level=1 << shift, gate_on=enable, gate_check=check)
    template = Path('gpio_pin.rt.in').read_text()
    return re.sub(r'@(\w+)@', lambda m: str(values[m[1]]), template)


def assign(routes, pins, normal, fast, other, shared=False):
    requested = [gpio(routes, n, shared) for n in pins + normal + fast]
    return reserve(routes, [f'{r[0]}:{r[2]}' for r in requested] + other, shared)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['all','driver','plan'])
    parser.add_argument('args', nargs='*')
    parser.add_argument('--name', choices=['custom','blink_io','uart','enet','frames','i2s','gpio','gpio_fast'], default='custom')
    parser.add_argument('--pin', type=int, action='append', default=[])
    parser.add_argument('--gpio', type=int, action='append', default=[])
    parser.add_argument('--fast-gpio', type=int, action='append', default=[])
    parser.add_argument('--route', action='append', default=[])
    parser.add_argument('--shared', action='store_true')
    args = parser.parse_args()
    regs, blocks, routes = catalog()
    if args.action == 'plan':
        for route in reserve(routes, args.args, args.shared):
            print(*route)
        raise SystemExit(0)
    if args.action == 'driver' and args.name == 'frames':
        # Four fixed descriptor words only. No arbitrary RAM access.
        for suffix, offset in [('rx_ctrl',0), ('rx_ptr',4), ('tx_ctrl',64), ('tx_ptr',68)]:
            regs['ring_'+suffix] = dict(block='RING', address=0x20270000+offset, bits=32, access='read-write')
    entries = dict(accessors(regs))
    clocks = gates(regs)
    fields = samples(regs)
    selectors = {v['address']: k for k,v in regs.items() if v['block'] == 'IOMUXC'}
    bus = mir('bus.rt', OUT/(args.name+'_bus.rtm'))
    if args.action == 'driver':
        path, = args.args
        text = Path(path).read_text()
        assigned = assign(routes, args.pin, args.gpio, args.fast_gpio, args.route, args.shared)
        simple = len(args.pin)
        extended = simple + len(args.gpio) + len(args.fast_gpio)
        for route in assigned[:simple]:
            text += pin_driver(route)
        if extended > simple:
            text += Path('gpio_policy.rt').read_text()
        for route in assigned[simple:extended]:
            text += gpio_driver(route, route[0] in args.fast_gpio, clocks)
        for route in assigned[extended:]:
            text += route_driver(route, selectors)[1]
        driver(OUT/args.name, text, entries, bus, clocks, fields)
    else:
        pairs = list(entries.items())
        for i in range(0, len(pairs), 150):
            compile_unit(OUT/f'bank{i//150:03}', dict(pairs[i:i+150]), '', bus)
        for pin in range(55):
            driver(OUT/f'pin{pin}', pin_driver(gpio(routes, pin, True)), entries, bus)
        for i in range(0, len(routes), 16):
            text = ''.join(route_driver(r, selectors)[1] for r in routes[i:i+16])
            driver(OUT/f'mux{i}', text, entries, bus)
        for i in range(0, len(clocks), 40):
            # Refer to each generated gate individually, never enable a whole bank.
            text = ''.join(f'pub unsafe fn test_{k}() {{ unsafe {{ enable_{k}(); }} }}\n'
                           for k in list(clocks)[i:i+40])
            driver(OUT/f'gate{i}', text, entries, bus, clocks)
        names = list(fields)
        for i in range(0, len(names), 110):
            # Request each sample without extra executable functions.
            driver(OUT/f'field{i}', '', entries, bus, clocks, fields, names[i:i+110])
        print(len(fields), 'readable fields')
        print(len(entries), 'accessors and 55 GPIO drivers compiled')
