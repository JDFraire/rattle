// SPDX-License-Identifier: Apache-2.0
#include <stdint.h>
using U = uint32_t;
extern "C" {
U pwm_top(U ticks) { return ticks > 1 && ticks <= 65536 ? ticks - 1 : 0; }
U pwm_span(U width, U dead) { return dead <= 2047 && width > dead ? width : 0; }
U xbar_a(U src) { return src <= 87 && src != 30 && src != 31 ? src : 0; }
U xbar_b(U src) {
    return src <= 57 && (src <= 1 || src >= 6) && src != 10 && src != 11 ? src : 0;
}
U wave_insert(U word, U keep, U bits) { return (word & keep) | bits; }
U wave_hits(U status, U enabled, U scope) { return status & enabled & scope; }
U wave_idle(U active) { return active == 0; }
}
