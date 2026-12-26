@ SPDX-License-Identifier: Apache-2.0
@ Optional cold-start probe only. Never invalidate an enabled cache.
@ No stack accesses before the final ISB. Cortex-M7, 32 KiB 4-way D-cache.
    ldr r0, =0xe000ed14          @ CCR
    ldr r1, [r0]
    tst r1, #65536
    bne cache_ready
    ldr r2, =0xe000ed84          @ CSSELR
    movs r3, #0
    str r3, [r2]
    dsb
    isb
    ldr r3, [r2, #-4]           @ CCSIDR
    ubfx r3, r3, #0, #28
    ldr r2, =((255 << 13) | (3 << 3) | 1)
    cmp r3, r2
    bne fault
    ldr r2, =0xe000ef60          @ DCISW
    movs r3, #255
1:  movs r4, #3
2:  lsls r5, r3, #5
    orr r5, r5, r4, lsl #30
    str r5, [r2]
    subs r4, #1
    bpl 2b
    subs r3, #1
    bpl 1b
    dsb
    orr r1, #65536
    str r1, [r0]
    dsb
    isb
cache_ready:
