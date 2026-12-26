# SPDX-License-Identifier: Apache-2.0
"""Check that the translator follows changed MIR and the C++ test catches it."""
from pathlib import Path
import os
import subprocess
import tempfile

from lower import lower

home = Path(os.environ['RATTLE_HOME'])
sdk = Path(os.environ['SDK'])
rt = home/'bin/rattle'
cc = sdk/'tools/arm/bin/arm-none-eabi-g++'
lib = home/'lib'
original = Path('src/lib.rt').read_text()
ref = Path('reference.h').read_text()
with tempfile.TemporaryDirectory() as tmp:
    d = Path(tmp)
    source = d/'lib.rt'
    mir = d/'blink.rtm'

    def translate(text):
        source.write_text(text)
        subprocess.run([rt, 'mir', '--library-crates', 'core', '--crate-name', 'blink',
                        '--interface', lib/'core.rti', '--codegen-interface', lib/'core.rtc',
                        '--output', mir, source], check=True)
        return lower(mir.read_bytes())

    mutant = translate(original.replace('if elapsed < 500', 'if elapsed <= 500'))
    if '<= 500u' not in mutant or '< 250u' not in translate(original.replace('500', '250')):
        raise AssertionError('MIR edits did not change generated code')
    # Test the same edit in the hand-written C++ reference under GNU++17.
    code = '#include <stdint.h>\n' + ref.replace('#pragma once', '')
    cpp = d/'edge.cpp'
    flags = [cc, '-std=gnu++17', '-mthumb', '-mcpu=cortex-m7', '-O2', '-c', cpp, '-o', d/'edge.o']
    cpp.write_text(code.replace('< 500u', '<= 500u'))
    subprocess.run(flags, check=True)
    # C++17 needs constexpr for this compile-time behavioral assertion.
    checked = code.replace('static inline', 'static constexpr') + '\nstatic_assert(blink(500, false), "edge");\n'
    cpp.write_text(checked)
    subprocess.run(flags, check=True)
    cpp.write_text(checked.replace('< 500u', '<= 500u'))
    result = subprocess.run(flags, capture_output=True, text=True, env={**os.environ, 'LC_ALL': 'C'})
    if result.returncode == 0 or 'static assertion failed' not in result.stderr:
        raise AssertionError(result.stderr)
    print('PASS: MIR changes propagated, C++ mutant compiled, explicit C++ assertion rejected it')
