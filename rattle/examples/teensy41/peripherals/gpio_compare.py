# SPDX-License-Identifier: Apache-2.0
"""Optional fixed-pin comparison. Instruction count is not a cycle estimate."""
import json
from pathlib import Path
import re
import sys
from unicorn import UC_HOOK_CODE
from unicorn.arm_const import UC_ARM_REG_SP
from test import run
from catalog import OUT, catalog, gates
from native import require, mir
from pac import accessors, driver, gpio, gpio_driver


def compare_map(header):
    _, _, routes = catalog()
    section = header.read_text().split('defined(ARDUINO_TEENSY41)', 1)[1].split('#elif', 1)[0]
    for n in range(55):
        _, pad, signal, *_ = gpio(routes, n, True)
        for suffix, expected in [('BIT', str(int(signal[-2:]))),
                                 ('PORTREG', f'GPIO{int(signal[4])+5}_DR'),
                                 ('CONFIG', 'IOMUXC_SW_MUX_CTL_PAD_GPIO_'+pad)]:
            match = re.search(rf'#define CORE_PIN{n}_{suffix}\s+(\S+)', section)
            require(match and match[1] == expected, (n, suffix, expected))


def measure(obj, name):
    cpu, call = run([OUT/obj], name, {0x42004000})
    steps, stacks = [], []

    def step(u, pc, size, _):
        steps.append(bytes(u.mem_read(pc, size)))
        stacks.append(0x20280000 - u.reg_read(UC_ARM_REG_SP))

    cpu.hook_add(UC_HOOK_CODE, step)
    _, events = call(name)
    require(events == [('store', 0x4200408c, 4, 8)] and
            steps.count(bytes.fromhex('bff34f8f')) == 1, (events, name))
    return dict(instructions=len(steps), max_stack_bytes=max(stacks))


if __name__ == '__main__':
    compare_map(Path(sys.argv[1]))
    regs, _, routes = catalog()
    clocks = gates(regs)
    text = Path('gpio_policy.rt').read_text()+gpio_driver(gpio(routes, 13), True, clocks)
    driver(OUT/'gpio_baseline', text, dict(accessors(regs)), mir('bus.rt', OUT/'compare.rtm'),
           clocks, fold_gpio=False)
    report = dict(pins_matched=55, before=measure('gpio_baseline.o', 'pin13_toggle_raw'),
                  rattle=measure('gpio_fast.o', 'pin13_toggle_raw'),
                  teensyduino=measure('gpio_control.o', 'control_toggle'))
    text = json.dumps(report, indent=2)+'\n'
    (OUT/'gpio_compare.json').write_text(text)
    print(text)
