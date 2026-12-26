# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, '..')
from prove import check

source = Path('policy.rt').resolve()
audio = Path("audio_policy.rt").resolve()
gpio = Path('gpio_policy.rt').resolve()
owner = Path('gpio_owner.rt').resolve()
manager = Path('resource.rt').resolve()
model = Path('resource_model.rt').resolve()
proofs = [Path('proofs/'+name+'.antt').resolve() for name in ('Lib', 'Invariants')]
dma = Path('dma_policy.rt').resolve()
dma_model = Path('dma_model.rt').resolve()
os.chdir('..')
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    check(root, source, False, 'peripheral policy')
    mutant = root/'mutant.rt'
    mutant.write_text(source.read_text().replace('bytes > 1518', 'bytes > 1519'))
    check(root, mutant, True, '1519-byte frame')
    check(root, audio, False, 'I2S')
    mutant.write_text(audio.read_text().replace('48000 { 672 }','48000 { 673 }'))
    check(root, mutant, True, 'I2S clock')
    check(root, gpio, False, 'GPIO')
    mutant.write_text(gpio.read_text().replace('0x1b000', '0x13000'))
    check(root, mutant, True, 'GPIO pull-up replaced with pull-down')
    check(root, owner, False, 'GPIO ownership and interrupt selection')
    check(root, manager, False, 'shared resource policies')
    combined = root/'manager.rt'
    combined.write_text(manager.read_text()+'\n'+owner.read_text()+'\n'+model.read_text())
    check(root, combined, False, 'resource transactions and conflict scan', proofs)
    mutant.write_text(manager.read_text().replace(
        'if held == presented { 1 }\n    else { 0 }', 'if held == presented { 1 }\n    else { 1 }'))
    check(root, mutant, True, 'foreign ticket accepted')
    for before, after, label in [
        ('else if blocked != 0 { 0 }', 'else if blocked != 0 { 1 }', 'conflicting bundle'),
        ('else if peer != 0 { 1 }', 'else if peer != 0 { 0 }', 'skipped peer'),
        ('{ candidate } else { 0 }', '{ candidate } else { candidate }', 'failed setup published'),
        ('{ 0 } else { users - 1 }', '{ 0 } else { users }', 'leaked gate'),
    ]:
        if manager.read_text().count(before) != 1:
            raise ValueError('mutation site changed: '+label)
        mutant.write_text(manager.read_text().replace(before, after))
        check(root, mutant, True, label)
    mutant.write_text(combined.read_text().replace(
        '    ticket\n}', '    if ticket == 0 { *last = 0; }\n    ticket\n}', 1))
    check(root, mutant, True, 'epoch lost', proofs)

    joined = root/'dma.rt'
    joined.write_text(manager.read_text()+'\n'+dma.read_text()+'\n'+dma_model.read_text())
    check(root, joined, False, 'eDMA and DMAMUX ownership')
    for before, after, label in [
        ('bytes > 512', 'bytes > 516', 'oversized DMA copy'),
        ('(requests & mask) != 0', '(requests & 0) != 0', 'pending DMA release'),
        ('owner != ticket', 'owner != owner', 'foreign DMA ticket'),
        ('else if listeners != 0 { 0 }', 'else if listeners != 0 { 1 }', 'release with live listener'),
        ('(ctr & 0xf0000) == 0x30000', '(ctr & 0xf0000) == 0', 'wrong cache line'),
        ('(csr & 0xb8) != 8', '(csr & 0xa8) != 8', 'bank still linked'),
        ('channel > 3 { 0 }', 'channel > 2 { 0 }', 'invalid PIT channel'),
        ('source > 127', 'source > 128', 'DMAMUX reserved bit'),
    ]:
        if dma.read_text().count(before) != 1:
            raise ValueError(label)
        mutant.write_text(dma.read_text().replace(before, after))
        check(root, mutant, True, label)
