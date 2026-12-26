// SPDX-License-Identifier: Apache-2.0
// Same snapshot, register ABI and return codes as dma_result.
#include <stdint.h>
extern "C" uint32_t dma_result(uint32_t csr, uint32_t errors, uint32_t mask) {
    if (errors & mask) return 3;
    return (csr & 0xc1u) == 0x80u ? 2 : 1;
}
extern "C" uint32_t dma_quiet(uint32_t csr, uint32_t requests, uint32_t mask, uint32_t mux) {
    return !(csr & 0x41u) && !(requests & mask) && mux == 0;
}
extern "C" uint32_t dma_route(uint32_t source) {
    return source && source < 128 ? (source | 0x80000000u) : 0u;
}
extern "C" uint32_t dma_length(uint32_t bytes, uint32_t source) {
    if (bytes > 512 || (bytes & 3u)) return 0;
    return !source || bytes == 512 ? bytes : 0u;
}
extern "C" uint32_t dma_permit(uint32_t owner, uint32_t key, uint32_t n, uint32_t assigned) {
    return owner && owner == key && n < 32 && n == assigned;
}
extern "C" uint32_t dma_cache_ok(uint32_t ccr, uint32_t clock, uint32_t ctr) {
    if ((clock & 192) != 192) return 0;
    if (!(ccr & 65536)) return 1;
    return (ctr & 0xf0000) == 0x30000 ? 2 : 0;
}
extern "C" uint32_t dma_bank(uint32_t state, uint32_t csr, uint32_t errors, uint32_t mask) {
    if ((errors & mask) || (csr & 184) != 8) return 0;
    if (state == 1 && (csr & 7936) == 256) return 1;
    if (state == 2 && !(csr & 7936)) return 2;
    return 0;
}
extern "C" uint32_t dma_releasable(uint32_t active, uint32_t listeners) {
    return !(active | listeners);
}
extern "C" uint32_t dma_trigger(uint32_t n) {
    return n < 4 ? 0xe0000000 : 0;
}
extern "C" uint32_t dma_hits(uint32_t flags, uint32_t listeners, uint32_t pair) {
    return flags & listeners & pair;
}
