// SPDX-License-Identifier: Apache-2.0
// Standalone Cortex-M7 control with the same shared vector, RAM and W1C semantics.
#include <stdint.h>
extern "C" {
extern volatile uint32_t banks[], slots[];
extern const uint8_t pin_numbers[];
void irq_control() {
    uint32_t previous;
    asm volatile("mrs %0, primask\n cpsid i" : "=r"(previous) :: "memory");
    for (unsigned i = 0; i < 4; ++i) {
        uint32_t subscribers = banks[8 + i*2];
        if (!subscribers) continue;
        auto port = reinterpret_cast<volatile uint32_t *>(0x42000000 + i*0x4000);
        uint32_t status = port[6];
        uint32_t enabled = port[5];
        uint32_t hits = status & enabled & subscribers;
        if (!hits) continue;
        uint32_t level = hits & banks[9 + i*2];
        if (level) {
            port[5] = enabled & ~level;
            asm volatile("dsb" ::: "memory");
        }
        port[6] = hits;
        asm volatile("dsb" ::: "memory");
        do {
            unsigned n = pin_numbers[i*32 + __builtin_ctz(hits)];
            auto &count = slots[n*4 + 3];
            uint32_t next = count + 1;
            if (next != UINT32_MAX) count = next;
            hits &= hits - 1;
        } while (hits);
    }
    asm volatile("dsb\n sev\n msr primask, %0" :: "r"(previous) : "memory");
}
}
