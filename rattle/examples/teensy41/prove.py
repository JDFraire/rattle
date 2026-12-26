# SPDX-License-Identifier: Apache-2.0
"""Run Rattle's theorem and typing steps with the pinned Linux proof cache."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

SRC = Path(os.environ['LOGIC_SRC']).resolve()
CACHE = Path(os.environ['CHECKED']).resolve()
HOME = Path(os.environ['RATTLE_HOME']).resolve()


def call_table(root):
    # Same lock, license stripping and module names as logic/linux/table/*.bzl.
    lock = SRC / 'rattle/logic/linux/table/model.lock'
    modules = {}
    for line in lock.read_text().splitlines():
        digest, name = line.split()
        text = (SRC/'x86-model'/name).read_text()
        if text.startswith('-- Copyright '):
            text = re.sub(r'\A(?:--[^\n]*\n)*?-- (?:SPDX-License-Identifier: |Modified by )[^\n]*\n', '', text)
        if hashlib.sha256(text.encode()).hexdigest() != digest:
            raise ValueError('wrong model: ' + name)
        file = root / name.split('/', 3)[3]
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(re.sub(r'(?<!\w)(X86|X86User)\.(?=[A-Z])', 'RattleCallTable.', text))
        p = file.with_suffix('')
        while p != root:
            modules.setdefault(p.parent, {})[p.name] = True
            p = p.parent
    for folder, children in modules.items():
        if not folder.with_suffix('.antt').exists():
            (folder/'Lib.antt').write_text(''.join(f'pub mod {n}\n' for n in children))


def logic_args(tmp):
    roots = {'std': 'lib', 'native': 'lib/native', 'text': 'lib/native-text',
             'collections': 'port/collections', 'seplogic': 'port/seplogic', 'reals': 'lib/reals'}
    build = (SRC/'rattle/bazel/BUILD.bazel').read_text().split('name = "linux_logic"')[0]
    args = ['--logic-hashes', tmp/'hashes', '--checked-logic', CACHE/'bazel/checked_logic']
    with (tmp/'hashes').open('w') as out:
        for path, name in re.findall(r'"//((?:antt:|logic/)[^"]+)": "(\w+)"', build):
            if path == 'logic/linux/table':
                folder = tmp/'table/src'
                call_table(folder)
            elif path.startswith('antt:'):
                folder = SRC/'antt'/roots[name]/'src'
            else:
                folder = SRC/'rattle'/path/'src'
            paths = sorted(p.relative_to(folder).as_posix() for p in folder.rglob('*.antt'))
            if not paths:
                raise ValueError(f'missing {folder}')
            data = b''.join((folder/p).read_bytes() + b'\0' for p in paths)
            digest = hashlib.sha256(len(data).to_bytes(8, 'little') + data).hexdigest()
            print(name, digest, *paths, file=out)
            args.extend(['--logic', f'{name}={folder}'])
    return args


def check(tmp, source, negative, label='blink', proof_files=()):
    common = ['--crate-name', 'blink', *logic_args(tmp),
              '--contracts', CACHE/'library/core/core.contracts']
    rt = HOME/'bin/rattle'
    theorem = tmp/'blink.theorem'
    proofs = proof_files or [Path('proofs/Lib.antt')]
    modules = [arg for file in proofs for arg in ('--antt', file.name+'='+str(file))]
    args = [rt, 'theorem', '--untracked', '--threads', '4', '--library-crates', 'core',
            '--interface', HOME/'lib/core.rti', '--codegen-interface', HOME/'lib/core.rtc',
            *modules, *common, '--output', theorem, source]
    if negative:
        result = subprocess.run(args, capture_output=True, text=True)
        output = result.stdout + result.stderr
        if result.returncode != 1 or 'goal returns-clause-unnamed-2' not in output:
            raise RuntimeError('expected the second postcondition to fail: ' + output[:800])
        print(f'PASS: {label} mutant failed the second postcondition')
        return
    subprocess.run(args, check=True)
    subprocess.run([rt, 'typing', *common, '--output', tmp/'blink.typing', theorem], check=True)
    print(f'PASS: {label} theorem + typing (no ARM verdict)')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as folder:
        tmp = Path(folder)
        source = Path('src/lib.rt')
        if sys.argv[1:] == ['--negative']:
            text = source.read_text()
            if text.count('if elapsed < 500') != 1:
                raise ValueError('unexpected test source')
            source = tmp/'mutant.rt'
            source.write_text(text.replace('if elapsed < 500', 'if elapsed <= 500'))
            check(tmp, source, True)
        elif sys.argv[1:]:
            raise SystemExit('usage: python3 prove.py [--negative]')
        else:
            check(tmp, source, False)
