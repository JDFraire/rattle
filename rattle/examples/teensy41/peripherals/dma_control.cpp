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
