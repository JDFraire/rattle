# SPDX-License-Identifier: Apache-2.0
"""Specialize checked scalar GPIO access from validated MIR, or decline.

Keep every device load in order, with its DSB, even on failing paths.
A decision consumes exactly one fresh load or the incoming action.
"""
from operator import and_, eq, ne, gt


class Unsupported(Exception):
    pass


def expect(ok):
    if not ok:
        raise Unsupported


def immediate(value):
    # Small constants or a two-bit CCM gate shifted into its register.
    return value < 256 or (value % 3 == 0 and (value//3).bit_count() == 1)


def decisions(fn, functions, permissions):
    """Replay the short MIR paths with symbolic MMIO values and split on tests."""
    budget = 4096
    ops = {10: and_, 21: eq, 22: ne, 25: gt}

    class Split(Exception):
        pass

    def trace(choices):
        pending = None
        store = None
        path = iter(choices)

        def evaluate(current, args, depth):
            expect(depth < 8)
            env = dict(enumerate(args))

            def value(arg):
                kind, n = arg
                return env[n] if kind == 'local' else n

            def visit(stmts):
                nonlocal budget, pending, store
                for op, dst, *rest in stmts:
                    budget -= 1
                    expect(budget >= 0)
                    if op == 'call':
                        name, callee = functions[rest[0]]
                        inputs = [value(a) for a in rest[1]]
                        if name == 'load32':
                            addr, = inputs
                            expect(pending is None and store is None and (name, addr) in permissions)
                            # Distinguish reloads of the very same register.
                            pending = object()
                            env[dst] = (pending, addr, 0xffffffff)
                        elif name == 'store32':
                            addr, word = inputs
                            expect(store is None and pending is None and type(word) is int
                                   and (name, addr) in permissions)
                            store = (addr, word)
                            env[dst] = 0
                        else:
                            expect(callee is not None and name not in ('load8', 'load16', 'store8', 'store16'))
                            env[dst] = evaluate(callee, inputs, depth+1)
                    elif op == 'bin':
                        code, left, right = rest
                        a, b = value(left), value(right)
                        expect(code in ops and type(b) is int)
                        if type(a) is int:
                            env[dst] = ops[code](a, b)
                        else:
                            token, addr, mask = a
                            if code == 10:
                                env[dst] = (token, addr, mask & b)
                            else:
                                env[dst] = (token, addr, mask, code, b)
                    elif op == 'if':
                        cond = value(dst)
                        if type(cond) is not bool:
                            token, addr, mask, code, b = cond
                            expect(token is pending and store is None)
                            pending = None
                            take = next(path, None)
                            if take is None:
                                raise Split(addr, mask, code, b)
                            cond = take
                        visit(rest[0] if cond else rest[1])
                    elif op == 'copy':
                        env[dst] = value(rest[0])
                    else:
                        raise Unsupported

            visit(current[3][:-1])
            return value(current[3][-1][1])

        try:
            result = evaluate(fn, [(None, None, 0xffffffff)] if fn[0] else [], 0)
        except Split as split:
            expect(len(choices) < 12)
            return (*split.args, trace(choices+[True]), trace(choices+[False]))
        expect(pending is None and type(result) is int)
        return (result, store)

    return trace([])


def checked(name, fn, functions, permissions):
    """Recognize the complete guard chain and terminal read or alias dispatch."""
    try:
        writing = name.endswith('_write')
        fail = 0 if writing else 2
        expect(fn[:2] == (['word'] if writing else [], 'word'))
        tree = decisions(fn, functions, permissions)
        code = [f'.section .text.{name},"ax"', '.balign 4', f'.global {name}',
                '.thumb_func', name+':']
        if writing:
            expect(tree[:5] == (None, 0xffffffff, 25, 2, (0, None)))
            code += ['cmp r0, #2', 'bhi 9f']
            tree = tree[5]

        # A literal pair reads two addresses from flash, never two MMIO words.
        # Keep each page base live until the next pair is needed.
        pages = []
        loads = 0
        while len(tree) == 6 and tree[0] is not None:
            loads += 1
            expect(loads <= 7)  # Keep CBZ in range for the supported GPIO chains.
            addr, mask, op, rhs, yes, no = tree
            page = addr & ~4095
            if not pages or page != pages[-1]:
                pages.append(page)
                if len(pages) % 2:
                    code.append(f'ldrd r1, r2, .L{name}_pair{len(pages)}')
            base = 1 if len(pages) % 2 else 2
            code += [f'ldr r3, [r{base}, #{addr-page}]', 'dsb']
            expect(op in (21, 22))
            if not writing and (yes, no) == ((0, None), (1, None)):
                expect(op == 21 and rhs == 0 and mask.bit_count() == 1)
                code += [f'ubfx r0, r3, #{mask.bit_length()-1}, #1', 'bx lr']
                tree = None
                break
            if no == (fail, None):
                yes, no = no, yes
                op = 22 if op == 21 else 21
            expect(yes == (fail, None))
            if mask.bit_count() == 1 and rhs in (0, mask):
                branch_zero = (op == 21) == (rhs == 0)
                # Move the tested bit to N. A 16-bit LSLS also covers bit 31.
                code += [f'lsls r3, r3, #{32-mask.bit_length()}', 'bpl 9f' if branch_zero else 'bmi 9f']
            elif mask == 0xffffffff and rhs == 0 and op == 21:
                if loads >= 4:
                    code.append('cbz r3, 9f')
                else:
                    code += ['cmp r3, #0', 'beq 9f']
            else:
                expect(immediate(rhs))
                if mask != 0xffffffff:
                    expect(immediate(mask))
                    code.append(f'and r3, r3, #{mask}')
                code += [f'cmp r3, #{rhs}', 'beq 9f' if op == 21 else 'bne 9f']
            tree = no
        expect(1 <= len(pages) <= 6)
        if writing:
            expect(tree[:4] == (None, 0xffffffff, 21, 0))
            expect(tree[5][:4] == (None, 0xffffffff, 21, 1))
            leaves = [tree[4], tree[5][4], tree[5][5]]
            expect(all(len(t) == 2 and t[0] == 1 and t[1] is not None for t in leaves))
            aliases = [t[1][0] for t in leaves]
            mask = leaves[0][1][1]
            expect(mask.bit_count() == 1 and all(t[1][1] == mask for t in leaves))
            # r0 is still the incoming action. The first guard bounds the table.
            literal = f'movs r2, #{mask}' if mask < 256 else f'mov.w r2, #{mask}'
            code += ['adr r1, 8f', 'ldr r1, [r1, r0, lsl #2]', literal,
                     'str r2, [r1]', 'dsb', 'movs r0, #1', 'bx lr']
        else:
            expect(tree is None)
        code += ['9:', f'movs r0, #{fail}', 'bx lr', f'.size {name}, .-{name}', '.balign 4']
        if writing:
            code.append('8: .word '+', '.join(map(str, aliases)))
        if len(pages) % 2:
            pages.append(0)
        for i in range(0, len(pages), 2):
            code.append(f'.L{name}_pair{i+1}: .word {pages[i]}, {pages[i+1]}')
        return code + ['.ltorg']
    except Unsupported:
        return None
