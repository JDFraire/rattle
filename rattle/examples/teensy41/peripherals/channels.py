# SPDX-License-Identifier: Apache-2.0
"""One nonblocking operation on a configured controller. No pin/clock side effects."""
from catalog import catalog, OUT, gates
from pac import accessors, samples, driver
from native import mir

# status field, data register, payload mask. SAI uses channel zero.
FAMILIES = [
    ('lpuart', 8, 'stat__tdre', 'data', 255),
    ('lpspi', 4, 'sr__tdf', 'tdr', 0xffffffff),
    ('lpi2c', 4, 'msr__tdf', 'mtdr', 255),
    ('sai', 3, 'tcsr__frf', 'tdr_0', 0xffffffff),
    ('usdhc', 2, 'pres_state__bwen', 'data_buff_acc_port', 0xffffffff),
]


def units():
    for family, count, status, data, mask in FAMILIES:
        for i in range(1, count+1):
            base = family+str(i)
            yield base, status, ('tdr0' if base in ('sai2','sai3') else data), mask


def source():
    code = ''
    for base, status, data, mask in units():
        code += f"""
pub unsafe fn {base}_try_put(value: u32) -> u32 {{
    unsafe {{
        if sample_{base}_{status}() == 0 {{ 0 }} else {{
            write_{base}_{data}(keep_bits(value, {mask}));
            1
        }}
    }}
}}
"""
    for adc in ['adc1','adc2']:
        code += f"""
pub unsafe fn {adc}_poll() -> u32 {{
    unsafe {{
        if sample_{adc}_hs__coco0() == 0 {{ 0 }} else {{
            set_bits(read_{adc}_r0(), 0x80000000)
        }}
    }}
}}
"""
    return code


if __name__ == '__main__':
    regs, _, _ = catalog()
    driver(OUT/'channels', source(), dict(accessors(regs)), mir('bus.rt', OUT/'channels_bus.rtm'),
           gates(regs), samples(regs))
