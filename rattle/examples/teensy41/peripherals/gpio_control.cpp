// SPDX-License-Identifier: Apache-2.0
#include <Arduino.h>

// Same fixed pin, alias write and barrier as pin13_toggle_raw on GPIO7.
extern "C" void control_toggle() {
    digitalToggleFast(13);
    __asm__ volatile("dsb" ::: "memory");
}

// Independent C++ reference for the checked API. Each device access ends in DSB.
static inline uint32_t sample(volatile uint32_t &reg) {
    uint32_t value = reg;
    __asm__ volatile("dsb" ::: "memory");
    return value;
}

static inline bool active() {
    return (sample(CCM_CCGR4) & 60) == 60 &&
           (sample(IOMUXC_GPR_GPR27) & 8) != 0 &&
           sample(CORE_PIN13_CONFIG) == 5 && sample(CORE_PIN13_PADCONFIG) != 0;
}

extern "C" uint32_t control_write(uint32_t action) {
    if (action > 2 || !active() || !(sample(GPIO7_GDIR) & 8)) return 0;
    if (action == 0) GPIO7_DR_CLEAR = 8;
    else if (action == 1) GPIO7_DR_SET = 8;
    else digitalToggleFast(13);
    __asm__ volatile("dsb" ::: "memory");
    return 1;
}

extern "C" uint32_t control_read() {
    if (!active() || (sample(GPIO7_GDIR) & 8)) return 2;
    return (sample(GPIO7_PSR) >> 3) & 1;
}
