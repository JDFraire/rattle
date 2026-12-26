# SPDX-License-Identifier: Apache-2.0
"""Translate one scalar Rattle function to a Teensyduino inline header.

See compiler/{mir/src/{item,body,operator,rvalue,ty,pack},encoding/src/checksum}.rt.
Only the tested v1 shapes are accepted. No pointer, call, cast or arithmetic ABI.
"""
from pathlib import Path
import sys

MASK = (1 << 64) - 1
SEED = 0x8F3AD52C69E41B7D


def checksum(payload):
    """The .rtm checksum includes a final block even for aligned input."""
    def mix(state, word):
        x = state ^ ((word * 0xD6B14C937E25A8F7) & MASK)
        return ((x << 29 | x >> 35) * SEED) & MASK

    lanes = [SEED] * 4
    padded = payload + bytes(32 - len(payload) % 32)
    for pos in range(0, len(padded), 8):
        lane = pos // 8 % 4
        lanes[lane] = mix(lanes[lane], int.from_bytes(padded[pos:pos+8], 'little'))
    state = len(payload)
    for lane in lanes:
        state = mix(state, lane)
    return state.to_bytes(8, 'little')


class Reader:
    def __init__(self, raw):
        self.data = raw
        self.pos = 0

    def take(self, n):
        start = self.pos
        self.pos += n
        if self.pos > len(self.data):
            raise ValueError("truncated MIR")
        return self.data[start:self.pos]

    def number(self, n=1):
        return int.from_bytes(self.take(n), 'little')

    def expect(self, expected):
        if self.take(len(expected)) != expected:
            raise ValueError(f"unsupported MIR at {self.pos - len(expected)}")

    def end(self):
        if self.pos != len(self.data):
            raise ValueError("trailing MIR")

    def items(self, decode):
        count = self.number()
        if not 2 <= count < 255:
            raise ValueError("expected a short nonempty list")
        sub = Reader(self.take(self.number(4)))
        items = [decode(sub) for _ in range(count - 1)]
        sub.end()
        return items

    def ty(self):
        # The frontend allocates extra scratch slots. Reject any use of them.
        tag = self.number()
        if tag == 6:
            self.expect(bytes([2]))
            return 'uint32_t'
        if tag == 1:
            return 'bool'
        if tag in (0, 2, 4, 5):
            return None
        raise ValueError("unsupported type")

    def operand(self):
        tag = self.number()
        if tag == 0:
            return ('copy', self.number())
        if tag == 1 and self.ty() == 'uint32_t':
            value = self.number(8)
            if value < 2**32:
                return ('constant', value)
        raise ValueError("unsupported operand")

    def value(self):
        tag = self.number()
        if tag == 0:
            return self.operand()
        if tag == 1:
            self.expect(bytes([1, 1]))  # Not, Bool
            return ('!', self.operand())
        if tag == 2:
            op = {21: '==', 22: '!=', 23: '<', 24: '<=', 25: '>', 26: '>='}.get(self.number())
            if op and self.ty() == 'uint32_t':
                return (op, self.operand(), self.operand())
        raise ValueError("unsupported rvalue")

    def statement(self):
        tag = self.number()
        if tag == 0:
            return ('assign', self.number(), self.value())
        if tag == 8:
            return ('if', self.operand(), self.items(Reader.statement), self.items(Reader.statement))
        if tag == 13:
            return ('return', self.operand())
        raise ValueError("unsupported statement")


def decode(data):
    if len(data) > 4096 or checksum(data[58:-8]) != data[-8:]:
        raise ValueError("bad MIR checksum or size")
    r = Reader(data[:-8])
    r.expect(b'rattle 178810e5606b0129 mir\n\n')
    # Empty versions and default type-depth limit, each independently checksummed.
    for field in (bytes(7) + bytes(2), (128).to_bytes(4, 'little')):
        r.expect(field)
        r.expect(checksum(field[-2:] if len(field) == 9 else field))
    r.expect(bytes([1]))  # one function
    r.take(8)  # ItemId, no cross references
    r.expect(b'\x0cblink::blink')
    f = Reader(r.take(r.number(4)))
    r.expect(bytes([0, 0]))  # no declarations or foreign names
    r.end()
    f.expect(bytes([0, 0]))  # no generics
    params, result, slots = f.items(Reader.ty), f.ty(), f.items(Reader.ty)
    if params != ['uint32_t', 'bool'] or result != 'bool':
        raise ValueError("unexpected blink ABI")
    f.expect(bytes([0]))  # Start
    body = f.items(Reader.statement)
    f.end()
    return params + slots, body


def lower(data):
    types, body = decode(data)
    used = set()

    def expr(e, expected, ready):
        op, *args = e
        if op == 'copy':
            i = args[0]
            if i in ready and types[i] == expected:
                return f'v{i}'
        elif op == 'constant' and expected == 'uint32_t':
            return f'{args[0]}u'
        elif expected == 'bool':
            if op == '!':
                return '!' + expr(args[0], 'bool', ready)
            left, right = [expr(arg, 'uint32_t', ready) for arg in args]
            return f'({left} {op} {right})'
        raise ValueError("uninitialized or mistyped operand")

    lines = []

    def block(stmts, ready, indent):
        for op, *args in stmts:
            if op == 'assign':
                i, value = args
                if not 2 <= i < len(types) or not types[i]:
                    raise ValueError("unsupported destination")
                lines.append(indent + f'v{i} = {expr(value, types[i], ready)};')
                used.add(i)
                ready.add(i)
            elif op == 'if':
                cond, yes, no = args
                lines.append(indent + "if (" + expr(cond, 'bool', ready) + ") {")
                a = block(yes, ready.copy(), indent + '    ')
                lines.append(indent + "} else {")
                b = block(no, ready.copy(), indent + '    ')
                lines.append(indent + "}")
                ready = a & b
            else:
                raise ValueError("only one final return is supported")
        return ready

    if body[-1][0] != 'return':
        raise ValueError("missing return")
    ready = block(body[:-1], {0, 1}, '    ')
    result = expr(body[-1][1], 'bool', ready)
    return '\n'.join(['#pragma once', 'static inline bool blink(uint32_t v0, bool v1) {',
                      *(f'    {types[i]} v{i};' for i in sorted(used)), *lines,
                      f'    return {result};', '}', ''])


if __name__ == '__main__':
    Path(sys.argv[2]).write_text(lower(Path(sys.argv[1]).read_bytes()))
