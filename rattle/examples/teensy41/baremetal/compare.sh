#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Optional laboratory control only. Requires the *previous* PJRC SDK.
set -euo pipefail
cd "$(dirname "$0")/.."
sdk=$(realpath "${SDK:-.sdk}")
test -f "$sdk/avr/cores/teensy4/yield.cpp"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r src Makefile main.cpp reference.h lower.py test.py "$work/"
(
  cd "$work"
  sed -i 's/-DUSB_SERIAL/-DUSB_DISABLED/g' Makefile
  # The disabled profile in 1.62 lacks this declaration and a fault-path hook.
  echo 'extern void serialEvent(void) __attribute__((weak));' > callback.h
  echo 'out/core/yield.cpp.o: CPP += -include callback.h' >> Makefile
  echo 'extern "C" void usb_isr(void) {}' >> main.cpp
  make -j6 -s SDK="$sdk" test
)
