# SPDX-License-Identifier: Apache-2.0
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, '..')
from prove import check

source = Path('policy.rt').resolve()
os.chdir('..')
with tempfile.TemporaryDirectory() as d:
    root = Path(d)
    check(root, source, False, 'peripheral policy')
    mutant = root/'mutant.rt'
    mutant.write_text(source.read_text().replace('bytes > 1518', 'bytes > 1519'))
    check(root, mutant, True, '1519-byte frame')
