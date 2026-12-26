# SPDX-License-Identifier: Apache-2.0
"""Run actual Thumb instructions. MMIO is backed by pages, never by a device."""
import importlib.util
import json
import subprocess
import sys
from elftools.elf.elffile import ELFFile
from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_MEM_WRITE,
                     UC_MODE_MCLASS, UC_MODE_THUMB, UC_PROT_READ, UC_PROT_EXEC)
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_SP,
                               UC_CPU_ARM_CORTEX_M7)
from catalog import catalog, gates, reserve, OUT
from native import CROSS, require, mir
from pac import accessors, driver, gpio, samples

sys.path.insert(0, '../baremetal')
spec = importlib.util.spec_from_file_location('blink_test', '../baremetal/test.py')
blink = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blink)


def run(objects, entry, pages, isolated=False):
    dest = OUT/('measure.elf' if isolated else 'test.elf')
    options = ['--gc-sections'] if isolated else []
    subprocess.run([CROSS+'ld', *options, '-Ttext=0x100000', '-e', entry, '-o', dest, *objects], check=True)
    with dest.open('rb') as stream:
        elf = ELFFile(stream)
        text = elf.get_section_by_name('.text').data()
        symbols = {s.name: s['st_value'] for s in elf.get_section_by_name('.symtab').iter_symbols()
                   if s['st_info']['type'] == 'STT_FUNC'}
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    u.mem_map(0x100000, (len(text)+4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_write(0x100000, text)
    u.mem_map(0x2027f000, 4096)
    for page in pages:
        u.mem_map(page, 4096)
    events = []

    def trace(cpu, op, addr, size, value, ctx):
        if op != UC_MEM_WRITE and 0x100000 <= addr < 0x100000+len(text):
            return  # Thumb literal pool
        if 0x2027fc00 <= addr < 0x20280000:
            return
        events.append(('store' if op == UC_MEM_WRITE else 'load', addr, size, value))

    u.hook_add(UC_HOOK_MEM_WRITE | UC_HOOK_MEM_READ, trace)
    stop = 0x80000

    def call(name, arg=0, second=0, third=0):
        events.clear()
        u.reg_write(UC_ARM_REG_SP, 0x20280000)
        u.reg_write(UC_ARM_REG_LR, stop|1)
        u.reg_write(UC_ARM_REG_R0, arg)
        u.reg_write(UC_ARM_REG_R1, second)
        u.reg_write(UC_ARM_REG_R2, third)
        u.emu_start(symbols[name]|1, stop, count=4096)
        require(u.reg_read(UC_ARM_REG_PC) == stop and u.reg_read(UC_ARM_REG_SP) == 0x20280000, name)
        return u.reg_read(UC_ARM_REG_R0), list(events)

    return u, call


def check_registers(regs, entries):
    pages = {r['address'] & ~4095 for r in regs.values()}
    banks = [OUT/f'bank{i//150:03}.o' for i in range(0, len(entries), 150)]
    u, call = run(banks, 'read_gpio2_psr', pages)
    count = 0
    for name, reg in regs.items():
        addr, size = reg['address'], reg['bits']//8
        mask = (1 << reg['bits'])-1
        payload = 0xcafebabe
        pattern = 0x87654321 & mask
        u.mem_write(addr, pattern.to_bytes(size, 'little'))
        if reg['access'] != 'write-only':
            result, events = call('read_'+name)
            require(events == [('load', addr, size, 0)] and result == pattern, (name, events, result))
            count += 1
        if reg['access'] != 'read-only':
            _, events = call('write_'+name, payload)
            require(events == [('store', addr, size, payload & mask)] and
                    int.from_bytes(u.mem_read(addr, size), 'little') == payload & mask, (name, events))
            count += 1
    require(count == len(entries), count)
    return count


def check_fields(regs, blocks, fields):
    from collections import Counter
    import csv
    names = list(fields)
    checked = Counter()
    coverage = Counter()
    reads = Counter()
    writes = Counter()
    for reg in regs.values():
        k = reg['block']
        reads[k] += int('read' in reg['access'])
        writes[k] += int('write' in reg['access'])
    for i in range(0,len(names),110):
        group = names[i:i+110]
        pages = {regs[fields[key][0]]['address'] & ~4095 for key in group}
        u, call = run([OUT/f'field{i}.o'], group[0], pages)
        for key in group:
            register, mask = fields[key]
            reg = regs[register]
            addr, size = reg['address'], reg['bits']//8
            for data in (0xaaaaaaaa, 0x55555555):
                u.mem_write(addr, data.to_bytes(4, 'little')[:size])
                answer, events = call(key)
                require(events == [('load',addr,size,0)] and answer == (data & mask), (key,events))
            checked[reg['block']] += 1
            coverage[reg['block']] |= mask
    require(all(coverage[b] for b in blocks), 'missing field coverage')
    with (OUT/'coverage.csv').open('w', newline='') as stream:
        writer = csv.writer(stream, lineterminator='\n')
        writer.writerow(['Bloque','Base','Registros','Lecturas','Escrituras','Campos leídos',
                         'Prueba de registros','Prueba física'])
        for name, meta in sorted(blocks.items()):
            writer.writerow([name,hex(meta['base']),meta['count'],reads[name],writes[name],
                             checked[name],'Emulación','Pendiente'])


def check_channels(regs, fields):
    from channels import units
    pages = {x['address'] & ~4095 for x in regs.values()}
    u, call = run([OUT/'channels.o'], 'adc1_poll', pages)
    count = 0
    for base, status, data, mask in units():
        reg, flag = fields['sample_'+base+'_'+status]
        addr = regs[reg]['address']
        u.mem_write(addr, bytes(4))
        name = base+'_try_put'
        require(call(name, 3) == (0, [('load',addr,4,0)]), name)
        u.mem_write(addr, flag.to_bytes(4,'little'))
        target = regs[base+'_'+data]['address']
        require(call(name,0xabcd4321) ==
                (1,[('load',addr,4,0),('store',target,4,0xabcd4321 & mask)]), name)
        count += 1
    for adc in ['adc1','adc2']:
        status = regs[adc+'_hs']['address']
        addr = regs[adc+'_r0']['address']
        require(call(adc+'_poll') == (0,[('load',status,4,0)]), adc)
        u.mem_write(status, b'\x01')
        u.mem_write(addr, b'\x45\x03')
        require(call(adc+'_poll') == (0x80000345,[('load',status,4,0),('load',addr,4,0)]), adc)
        count += 1
    return count


def check_pins(routes):
    for n in range(55):
        _, pad, signal, mux, mode, _, _, ctl = gpio(routes, n, True)
        group, bit = int(signal[4]), int(signal[-2:])
        mask = 1 << bit
        base = [0x401b8000, 0x401bc000, 0x401c0000, 0x401c4000][group-1]
        pages = {base, 0x400fc000, 0x400ac000, 0x401f8000}
        prefix = 'pin'+str(n)+'_'
        u, call = run([OUT/f'pin{n}.o'], prefix+'output', pages)
        for direction in ('output', 'input'):
            _, trace = call(prefix+direction)
            writes = {a: val for op,a,_,val in trace if op == 'store'}
            require(writes[base+4] == (mask if direction == 'output' else 0), n)
            require(writes[int(mux,0)] == int(mode,0) == 5 and int(ctl,0) in writes, n)
        for command, offset in [('high',0x84),('low',0x88)]:
            require(call(prefix+command)[1] == [('store', base+offset, 4, mask)], n)
        u.mem_write(base+8, b'\xff'*4)
        require(call(prefix+'sample')[0] == mask, n)


def check_routes(routes, clocks):
    for i in range(0, len(routes), 16):
        group = routes[i:i+16]
        key = lambda r: f'route_{r[0]}_{r[2].lower()}'
        _, call = run([OUT/f'mux{i}.o'], key(group[0]), {0x401f8000})
        for route in group:
            mux, mode, daisy, sel, ctl = [int(x,0) for x in route[3:]]
            events = [('store', ctl, 4, 0x30)]
            if daisy:
                events.append(('store', daisy, 4, sel))
            events.append(('store', mux, 4, mode | 16))
            require(call(key(route), 0x30, 16)[1] == events, route)
    for i in range(0, len(clocks), 40):
        group = list(clocks.items())[i:i+40]
        u, call = run([OUT/f'gate{i}.o'], 'enable_'+group[0][0], {0x400fc000})
        for k, (reg, mask) in group:
            addr = 0x400fc068 + 4*int(reg[-1])
            u.mem_write(addr, b'\x55'*4)
            require(call('enable_'+k)[1] == [('load', addr, 4, 0), ('store', addr, 4, 0x55555555 | mask)], k)


def check_uart():
    u, call = run([OUT/'uart.o'], 'serial_init', {0x40198000, 0x401f8000, 0x400fc000})
    writes = [(a,v) for op,a,_,v in call('serial_init')[1] if op == 'store']
    require(writes == [(0x400fc078,12), (0x400fc024,64), (0x400fc074,192),
                       (0x40198008,2), (0x40198008,0), (0x401f82b8,0x1b0b0),
                       (0x401f8550,1), (0x401f80c8,2), (0x401f82b4,0x30),
                       (0x401f8554,1), (0x401f80c4,2), (0x40198010,0xf00000d),
                       (0x40198018,0xc0000)], writes)
    for flags in [0,0x200000,0x800000,0xa00000]:
        u.mem_write(0x40198014, flags.to_bytes(4, 'little'))
        u.mem_write(0x4019801c, b'Z\xff\0\0')
        events = [('load', 0x40198014, 4, 0)]
        if flags == 0xa00000:
            events += [('load', 0x4019801c, 4, 0), ('store', 0x4019801c, 4, 90)]
        require(call('serial_echo')[1] == events, flags)


def uart_image():
    raw = (OUT/'uart.hex').read_bytes()
    with (OUT/'uart.elf').open('rb') as f:
        elf = ELFFile(f)
        entry = elf['e_entry']
        image = blink.parse_hex(raw, entry)
        require(image == elf.get_section_by_name('.image').data(), 'UART HEX')
        require(int.from_bytes(image[0x1004:0x1008], 'little') == entry, 'UART IVT')
    u = Uc(UC_ARCH_ARM, UC_MODE_MCLASS | UC_MODE_THUMB)
    u.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_M7)
    u.mem_map(0x60000000, (len(image)+4095) & ~4095, UC_PROT_READ | UC_PROT_EXEC)
    u.mem_write(0x60000000, image)
    for base in (0x2027f000, 0xe000e000, 0x400fc000, 0x401f8000, 0x40198000):
        u.mem_map(base, 4096)
    u.mem_write(0x40198014, (0xa00000).to_bytes(4, 'little'))
    u.mem_write(0x4019801c, b'R')
    sent = []

    def tx(cpu, op, addr, size, value, ctx):
        sent.append((size,value))
        cpu.emu_stop()

    u.hook_add(UC_HOOK_MEM_WRITE, tx, begin=0x4019801c, end=0x4019801f)
    u.emu_start(entry, 0, count=5000)
    require(sent == [(4,82)], sent)
    return len(image)


def rejects(fn, *args):
    try:
        fn(*args)
    except (KeyError, ValueError):
        return
    raise AssertionError('unexpectedly accepted invalid request')


if __name__ == '__main__':
    regs, blocks, routes = catalog()
    entries = dict(accessors(regs))
    require((len(regs),len(blocks),len(routes)) == (6473,117,459), 'catalog changed')
    checks = check_registers(regs, entries)
    fields = samples(regs)
    check_fields(regs, blocks, fields)
    channels = check_channels(regs, fields)
    check_pins(routes)
    check_routes(routes, gates(regs))
    check_uart()
    from network_test import descriptors, phy_case
    descriptors(run)
    phy_case(blink.parse_hex, "absent")
    enet_size = phy_case(blink.parse_hex, "connected")
    reserve(routes, ['0:LPUART6_RX','1:LPUART6_TX','18:LPI2C1_SDA','19:LPI2C1_SCL'])
    rejects(reserve, routes, ['13:LPSPI4_SCK','13:GPIO2_IO03'])
    rejects(reserve, routes, ['12:LPUART6_TX'])
    rejects(reserve, routes, ['42:GPIO3_IO15'])
    rejects(reserve, routes, ['0:LPUART6_RX','52:LPUART6_RX'], True)
    bus = mir('bus.rt', OUT/'bus.rtm')
    for expr in ['write_gpt1_cnt(0);', 'read_gpio2_dr_set();', 'store32(0x401ec024,0);']:
        rejects(driver, OUT/'bad', 'pub unsafe fn bad() { unsafe { '+expr+' } }', entries, bus)
    image, entry, result = blink.load()
    result.update(blink.execute(image, entry, rattle_io=True))
    result.update(channels=channels, fields=len(fields), blocks=len(blocks), registers=len(regs), accessors=checks, gpio_pins=55,
                  mux_options=len(routes), clock_gates=len(gates(regs)), uart_status_cases=4,
                  uart_image=uart_image(), enet_image=enet_size)
    print(json.dumps(result, indent=2))
    (OUT/'test.json').write_text(json.dumps(result, indent=2)+'\n')
