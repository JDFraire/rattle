# SPDX-License-Identifier: Apache-2.0
"""Leaf Thumb-2 emitter for the small scalar MIR subset in this example."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from lower import decode

CC = {'<': 'lo', '>=': 'hs', '>': 'hi', '<=': 'ls', '==': 'eq', '!=': 'ne'}


def emit(raw):
    types, body = decode(raw)
    regs = {0: 'r0', 1: 'r1'}
    free = ['r3', 'r2']
    code = ['.syntax unified', '.thumb', '.text', '.global blink', '.thumb_func', 'blink:']

    def read(arg, ty, ready):
        op, i = arg
        if op != 'copy' or i not in ready or types[i] != ty:
            raise ValueError('uninitialized or invalid operand')
        return regs[i]

    def assign(i, value, ready):
        if not 2 <= i < len(types) or types[i] != 'bool':
            raise ValueError('expected local bool')
        if i not in regs:
            if not free:
                raise ValueError('register budget exceeded')
            regs[i] = free.pop()
        dest = regs[i]
        op, *args = value
        if op in CC:
            lhs = read(args[0], 'uint32_t', ready)
            kind, n = args[1]
            if kind != 'constant':
                raise ValueError('expected literal rhs')
            code.extend([f'ldr ip, ={n}', f'cmp {lhs}, ip', f'mov.w {dest}, #0',
                         f'it {CC[op]}', f'mov{CC[op]} {dest}, #1'])
        elif op == '!':
            src = read(args[0], 'bool', ready)
            code.append(f'eor {dest}, {src}, #1')
        else:
            src = read(value, 'bool', ready)
            code.append(f'mov {dest}, {src}')
        ready.add(i)

    def block(stmts, ready):
        for op, *args in stmts:
            if op == 'assign':
                assign(*args, ready)
            elif op == 'if':
                cond, yes, no = args
                src = read(cond, 'bool', ready)
                n = len(code)
                code.extend([f'cmp {src}, #0', f'beq .Lelse{n}'])
                a = block(yes, ready.copy())
                code.extend([f'b .Lend{n}', f'.Lelse{n}:'])
                b = block(no, ready.copy())
                code.append(f'.Lend{n}:')
                ready = a & b
            else:
                raise ValueError('unsupported early return')
        return ready

    if body[-1][0] != 'return':
        raise ValueError('missing return')
    ready = block(body[:-1], {0, 1})
    result = read(body[-1][1], 'bool', ready)
    code.extend([f'mov r0, {result}', 'bx lr', '.size blink, .-blink', '.ltorg', ''])
    return '\n'.join(code)


if __name__ == '__main__':
    Path(sys.argv[2]).write_text(emit(Path(sys.argv[1]).read_bytes()))
