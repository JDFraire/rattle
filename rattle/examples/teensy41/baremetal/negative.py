# SPDX-License-Identifier: Apache-2.0
"""A changed Rattle comparison must change GPIO behavior at exactly 500 ms."""
from pathlib import Path
import subprocess
import tempfile
import sys

from elftools.elf.elffile import ELFFile
from test import execute, load, check
from thumb import emit

home = Path(sys.argv[1])
prefix = sys.argv[2]
original = Path('../src/lib.rt').read_text()
_, entry, _ = load()
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    src = d/'lib.rt'
    src.write_text(original.replace('if elapsed < 500', 'if elapsed <= 500'))
    subprocess.run([home/'bin/rattle', 'mir', '--crate-name', 'blink', '--library-crates', 'core',
                    '--interface', home/'lib/core.rti', '--codegen-interface', home/'lib/core.rtc',
                    '--output', d/'blink.rtm', src], check=True)
    asm = emit((d/'blink.rtm').read_bytes())
    check(asm != Path('out/blink.s').read_text(), 'unchanged assembly')
    (d/'blink.s').write_text(asm)
    subprocess.run([prefix+'as', '-mcpu=cortex-m7', '-mthumb', '-o', d/'blink.o', d/'blink.s'],
                   check=True)
    subprocess.run([prefix+'ld', '-T', 'flash.ld', '-o', d/'blink.elf', 'out/board.o', d/'blink.o'],
                   check=True)
    with (d/'blink.elf').open('rb') as f:
        elf = ELFFile(f)
        check(elf['e_entry'] == entry, 'entry changed')
        image = elf.get_section_by_name('.image').data()
    try:
        execute(image, entry)
    except AssertionError as error:
        # Index 1 was t=0. First high write one tick late, at t=501.
        if error.args != ((502, 0x401bc084, 8),):
            raise
        print('PASS: <= delayed the first edge from 500 to 501 ms')
    else:
        raise AssertionError('mutant went undetected')
