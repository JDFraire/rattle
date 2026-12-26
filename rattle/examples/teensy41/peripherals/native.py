# SPDX-License-Identifier: Apache-2.0
"""Restricted scalar MIR to Thumb for PAC accessors and short leaf drivers."""
from pathlib import Path
import os
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lower import Reader, checksum
from gpio_lower import checked

HOME = Path(os.environ.get('RATTLE_HOME', '../.sdk/rattle')).resolve()
CROSS = os.environ.get('CROSS', 'arm-none-eabi-')
OPS = {10: 'and', 11: 'orr', 12: 'eor'}
CONDS = {21: 'eq', 22: 'ne', 23: 'lo', 24: 'ls', 25: 'hi', 26: 'hs'}
WIDTH = {8: 'b', 16: 'h', 32: ''}
POLICIES = set(re.findall(r'pub fn (\w+)', Path('policy.rt').read_text()))
BUS = [op+str(n) for op in ('load', 'store') for n in WIDTH]


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def mir(source, dest):
    subprocess.run([HOME/'bin/rattle', 'mir', '--library-crates', 'core', '--crate-name', 'pac',
                    '--interface', HOME/'lib/core.rti', '--codegen-interface', HOME/'lib/core.rtc',
                    '--output', dest, source], check=True)
    return unpack(dest.read_bytes())


def unpack(raw):
    r = Reader(raw[:-8])
    r.expect(b'rattle 178810e5606b0129 mir\n\n')
    for field, payload in [(bytes(9), bytes(2)), ((128).to_bytes(4, 'little'), (128).to_bytes(4, 'little'))]:
        r.expect(field + checksum(payload))
    require(checksum(raw[r.pos:-8]) == raw[-8:], 'bad MIR checksum')
    count = r.number()
    require(6 <= count < 255, 'split the PAC into smaller crates')
    records = []
    for _ in range(count):
        ident = r.number(8)
        name = r.take(r.number()).decode()
        require(re.fullmatch('pac::[a-z][a-z0-9_]*', name), name)
        records.append((ident, name[5:], r.take(r.number(4))))
    return records, r.data[r.pos:]


class Scalar(Reader):
    def seq(self, decode):
        if self.data[self.pos] == 0:
            self.number()
            return []
        sub = Scalar(self.take_list())
        result = [decode(sub) for _ in range(self.count)]
        sub.end()
        return result

    def take_list(self):
        self.count = self.number()-1
        require(1 <= self.count <= 253, 'long MIR list')
        return self.take(self.number(4))

    def kind(self):
        tag = self.number()
        if tag == 6:
            self.expect(bytes([2]))
            return 'word'
        return {0: 'unit', 1: 'bool', 2: None, 4: None, 5: None}[tag]

    def arg(self):
        tag = self.number()
        if tag == 0:
            return 'local', self.number()
        require(tag == 1, 'operand')
        kind, v = self.kind(), self.number(8)
        require((kind == 'word' and v < 2**32) or (kind == 'unit' and v == 0), 'literal')
        return kind, v

    def statement(self):
        op = self.number()
        if op == 4:
            dst = self.number()
            self.expect(bytes([0]))
            callee = self.number(8)
            self.expect(bytes([0]))
            return 'call', dst, callee, self.seq(Scalar.arg)
        if op == 0:
            dst, tag = self.number(), self.number()
            if tag == 0:
                return 'copy', dst, self.arg()
            require(tag == 2, 'rvalue')
            code = self.number()
            if code in (0, 1):
                self.expect(bytes([0]))  # MIR Strict. Never accept wrapping or saturating here.
            require(self.kind() == 'word', 'binop type')
            return 'bin', dst, code, self.arg(), self.arg()
        if op == 8:
            return 'if', self.arg(), self.seq(Scalar.statement), self.seq(Scalar.statement)
        if op == 13:
            return 'return', self.arg()
        raise ValueError(('statement', op))


def parse(data):
    r = Scalar(data)
    r.expect(bytes(2))
    params, result, slots = r.seq(Scalar.kind), r.kind(), r.seq(Scalar.kind)
    require(len(params) <= 4 and all(t == 'word' for t in params) and result in ('unit','word'), 'ABI')
    r.expect(bytes(1))
    body = r.seq(Scalar.statement)
    r.end()
    require(body[-1][0] == 'return' and len(params)+len(slots) <= 120, 'shape')
    return params, result, slots, body


def function(name, parsed, functions, permissions, exporting):
    params, ret, slots, body = parsed
    types = params + slots
    size = ((len(types)+1)//2)*8
    external = exporting and name in {'phy_id', 'phy_link'}
    binding = '.local' if name in POLICIES and not external else '.global'
    code = [f'.section .text.{name},"ax"', f'{binding} {name}', '.thumb_func', name+':',
            'push {r4, lr}', f'sub sp, #{size}']

    def load(arg, reg, ready, kind='word'):
        tag, n = arg
        if tag == 'local':
            require(n in ready and types[n] == kind, ('local', name, n, kind))
            if kind != 'unit':
                code.append(f'ldr r{reg}, [sp, #{n*4}]')
        else:
            require(tag == kind, 'literal type')
            if kind != 'unit':
                code.append(f'ldr r{reg}, ={n}')

    def save(i, kind, ready):
        require(len(params) <= i < len(types) and types[i] == kind, ('dest', name, i, kind))
        if kind != 'unit':
            code.append(f'str r0, [sp, #{i*4}]')
        ready.add(i)

    def block(stmts, ready):
        for op, dst, *args in stmts:
            if op == 'call':
                ident, values = args
                target, (sig, result, _, _) = functions[ident]
                require(len(values) == len(sig), 'arity')
                for j, arg in enumerate(values):
                    load(arg, j, ready)
                if target in BUS:
                    require(values[0][0] == 'word' and (target, values[0][1]) in permissions,
                            ('not an allowed register access', name, target, values[0]))
                    suffix = WIDTH[int(re.search(r'\d+', target)[0])]
                    code.append(('ldr'+suffix+' r0' if target.startswith('load') else
                                 'str'+suffix+' r1')+', [r0]')
                    code.append('dsb')
                else:
                    code.append('bl '+target)
                save(dst, result, ready)
            elif op == 'bin':
                operator, a, b = args
                load(a, 0, ready)
                load(b, 1, ready)
                if operator in (0, 1):
                    # Preserve strict u32 overflow semantics even in an unchecked caller.
                    insn, ok = ('adds', 'bcc') if operator == 0 else ('subs', 'bcs')
                    code.extend([insn+' r0, r0, r1', ok+' 1f', 'udf #0', '1:'])
                    save(dst, 'word', ready)
                elif operator in OPS:
                    code.append(OPS[operator]+' r0, r0, r1')
                    save(dst, 'word', ready)
                else:
                    cond = CONDS[operator]
                    code.extend(['cmp r0, r1', 'mov.w r0, #0', 'it '+cond, 'mov'+cond+' r0, #1'])
                    save(dst, 'bool', ready)
            elif op == 'copy':
                load(args[0], 0, ready, types[dst])
                save(dst, types[dst], ready)
            elif op == 'if':
                load(dst, 0, ready, 'bool')
                label = '.L'+name+'_'+str(len(code))
                code.extend(['cmp r0, #0', 'beq '+label])
                yes = block(args[0], ready.copy())
                code.extend(['b '+label+'end', label+':'])
                no = block(args[1], ready.copy())
                code.append(label+'end:')
                ready = yes & no
            else:
                raise ValueError('early return')
        return ready

    for i in range(len(params)):
        code.append(f'str r{i}, [sp, #{i*4}]')
    ready = block(body[:-1], set(range(len(params))))
    load(body[-1][1], 0, ready, ret)
    code.extend([f'add sp, #{size}', 'pop {r4, pc}', f'.size {name}, .-{name}', '.ltorg'])
    return code


def constant_store(parsed, functions, permissions):
    """Fold only a closed, straight-line path ending in one known 32-bit store.

    The ordinary emitter still validates *every* function and branch. Interpret
    the actual scalar MIR, including transfer(), without assuming its result.
    Give up on reads, multiple writes, recursion, or unsupported operations.
    """
    stores = []
    budget = 64

    class Skip(Exception):
        pass

    def evaluate(fn, args, depth):
        if depth > 4:
            raise Skip
        locals_ = dict(enumerate(args))

        def value(arg):
            kind, n = arg
            return locals_[n] if kind == 'local' else n

        def visit(stmts):
            nonlocal budget
            for op, dst, *rest in stmts:
                budget -= 1
                if budget < 0:
                    raise Skip
                if op == 'call':
                    target, callee = functions[rest[0]]
                    inputs = [value(a) for a in rest[1]]
                    if target == 'store32' and not stores and (target, inputs[0]) in permissions:
                        stores.append(inputs)
                        locals_[dst] = 0
                    elif target in BUS:
                        raise Skip
                    else:
                        locals_[dst] = evaluate(callee, inputs, depth+1)
                elif op == 'bin' and rest[0] == 21:
                    locals_[dst] = value(rest[1]) == value(rest[2])
                elif op == 'bin' and rest[0] == 10:
                    locals_[dst] = value(rest[1]) & value(rest[2])
                elif op == 'copy':
                    locals_[dst] = value(rest[0])
                elif op == 'if':
                    visit(rest[0] if value(dst) else rest[1])
                else:
                    raise Skip

        visit(fn[3][:-1])
        return value(fn[3][-1][1])

    if parsed[:2] != ([], 'unit'):
        return None
    try:
        evaluate(parsed, [], 0)
    except Skip:
        return None
    return stores[0] if stores else None


MANAGER_API = dict(gpio_claim=3, gpio_release=2, gpio_get=2, gpio_put=3,
                gpio_listen=4, gpio_unlisten=2, gpio_events=2,
                   resource_claim=1, resource_valid=2, resource_release=2,
                   dma_start=4, dma_poll=3, dma_stop=3, dma_buffer=4,
                   dma_listen=4, dma_unlisten=3, dma_events=3,
                   dma_stream=3, dma_take=3, dma_submit=4,
                   timer_start=4, timer_once=4, timer_pwm=4, timer_stop=2,
                   timer_events=2, timer_count=2, timer_capture=2,
                   pwm_start=4, pwm_update=4, pwm_events=2, pwm_stop=2, pwm_ack=2,
                   xbar_connect=4, xbar_events=2, xbar_stop=2)


def build(path, source, permissions, base, fold_gpio=True, client=False, fold_dma=False, fold_timer=False, special=None):
    rt = path.with_suffix('.rt')
    prefix = 'gpio_api.rt' if client else 'bus.rt'
    imports = list(MANAGER_API) if client else BUS
    rt.write_text(Path(prefix).read_text()+'\n'+source)
    items, tail = mir(rt, path.with_suffix('.rtm'))
    require(items[:len(imports)] == base[0] and tail == base[1] and
            [n for _, n, _ in base[0]] == imports, 'foreign declarations changed')
    funcs = {}
    for k, name, data in items:
        if name not in imports:
            require(name not in BUS, 'reserved MMIO name')
            signature = parse(data)
        elif client:
            signature = (['word']*MANAGER_API[name], 'word', [], [])
        elif name.startswith('load'):
            signature = (['word'], 'word', [], [])
        else:
            signature = (['word', 'word'], 'unit', [], [])
        funcs[k] = name, signature
    require(len(funcs) == len(items), 'duplicate function ID')
    code = ['.syntax unified', '.thumb']
    for name, fn in funcs.values():
        if name not in imports:
            body = function(name, fn, funcs, permissions, path.name == 'enet')
            if fold_gpio and re.fullmatch(r'pin[0-9]+_toggle_raw', name):
                store = constant_store(fn, funcs, permissions)
                if store is not None:
                    addr, mask = store
                    body = [f'.section .text.{name},"ax"', '.balign 4', f'.global {name}',
                            '.thumb_func', name+':', 'ldrd r0, r1, 1f', 'str r1, [r0]',
                            'dsb', 'bx lr', f'.size {name}, .-{name}', f'1: .word {addr}, {mask}']
            if fold_gpio and re.fullmatch(r'pin[0-9]+_(read|write)', name):
                body = checked(name, fn, funcs, permissions) or body
            if fold_dma:
                from dma_lower import specialize
                body = specialize(name, fn, body)
            if fold_timer:
                from dma_lower import specialize
                from timer_lower import TREES
                body = specialize(name, fn, body, TREES)
            if special is not None:
                from dma_lower import specialize
                body = specialize(name, fn, body, special)
            code.extend(body)
    asm = path.with_suffix('.s')
    asm.write_text('\n'.join(code)+'\n')
    subprocess.run([CROSS+'as', '-mcpu=cortex-m7', '-mthumb', '-o', path.with_suffix('.o'), asm],
                   check=True)
