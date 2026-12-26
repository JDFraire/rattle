// SPDX-License-Identifier: Apache-2.0
#include <stdint.h>
extern "C" {
uint32_t timer_reload(uint32_t ticks, uint32_t limit) {
    return ticks > 1 && ticks <= limit ? ticks - 1 : 0;
}
uint32_t timer_edge(uint32_t edge) { return edge <= 3 ? edge : 0; }
uint32_t timer_hits(uint32_t status, uint32_t enabled, uint32_t scope) {
    return status & enabled & scope;
}
uint32_t timer_merge(uint32_t pending, uint32_t hits) {
    return pending | hits | ((pending & hits) ? 8u : 0u);
}
uint32_t timer_next(uint32_t armed, uint32_t hits) {
    return armed == 2 && hits ? 3 : armed;
}
uint32_t timer_release(uint32_t state) { return state == 0; }
}
