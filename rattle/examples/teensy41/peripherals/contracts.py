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
    mutant.write_text(owner.read_text().replace(
        'if held == presented { 1 }\n    else { 0 }', 'if held == presented { 1 }\n    else { 1 }'))
    check(root, mutant, True, 'GPIO foreign ticket accepted')
