// SPDX-License-Identifier: Apache-2.0
#include <Arduino.h>

// Same fixed pin, alias write and barrier as pin13_toggle_raw on GPIO7.
extern "C" void control_toggle() {
    digitalToggleFast(13);
    __asm__ volatile("dsb" ::: "memory");
}
