#pragma once
static inline bool blink(uint32_t elapsed, bool level) {
    return elapsed < 500u ? level : !level;
}
