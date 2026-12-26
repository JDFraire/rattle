@ SPDX-License-Identifier: Apache-2.0
@ Caller holds PRIMASK and a verified channel lease throughout each operation.
.equ SG_BASE, 0x20258000
.equ CLEAN, 0xe000ef68
.equ INVALIDATE, 0xe000ef5c
.equ BOTH, 0xe000ef70
.section .gpio_ram,"aw",%nobits
.balign 4
dma_lengths: .space 64            @ private validated byte counts
dma_modes: .space 32              @ 0 idle, 1 uncached, 2 cached
dma_banks: .space 32              @ 1/2 next A/B, 3/4 borrowed A/B, 5 closing
.text
.global dma_stream, dma_take, dma_submit
.thumb_func
dma_stream:
    movs r12, #7
    b dma_enter
.thumb_func
dma_take:
    movs r12, #8
    b dma_enter
.thumb_func
dma_submit:
    movs r12, #9
    b dma_enter

@ r0 is an aligned plan address, r1 the positive byte count, r2 the SCB
@ operation. The final partial line belongs entirely to this allocation.
dma_maintain:
    dsb
    ldr r3, =dma_modes
    ldrb r3, [r3, r4]
    cmp r3, #2
    bne 2f
    lsrs r3, r0, #28
    cmp r3, #2
    bne 2f                      @ never perform maintenance on a FIFO
1:  str r0, [r2]
    adds r0, #32
    subs r1, #32
    bhi 1b
    dsb
    isb
2:  bx lr

dma_prepare_cache:
    push {r6, lr}
    ldr r0, =dma_lengths
    strh r10, [r0, r4, lsl #1]
    ldr r0, [r5, #8]
    mov r1, r10
    ldr r2, =CLEAN
    bl dma_maintain
    ldr r0, [r5, #12]
    mov r1, r10
    ldr r2, =BOTH
    pop {r6, lr}
    b dma_maintain

dma_finish_cache:
    ldr r0, [r5, #12]
    ldr r1, =dma_lengths
    ldrh r1, [r1, r4, lsl #1]
    ldr r2, =INVALIDATE
    b dma_maintain

@ Make two terminal, 32-byte aligned TCDs. Neither can loop back to a
@ borrowed bank. The initial live TCD alone gets an outgoing edge to B.
dma_build_pair:
    push {r4-r7,r10,lr}
    and r10, r0, #2
    orr r10, r10, #8           @ DREQ, optional INTMAJOR
    ldr r6, =SG_BASE
    add r6, r6, r4, lsl #6
    ldr r0, =dma_banks
    movs r1, #1
    strb r1, [r0, r4]
    movs r7, #0
1:  ldr r0, [r5, #8]
    ldr r1, [r5, #12]
    ldr r2, [r5, #16]
    cmp r2, #0
    ite eq
    addeq r1, r7
    addne r0, r7
    str r0, [r6]
    str r1, [r6, #16]
    strh r2, [r6, #4]
    ldr r0, [r5, #20]
    strh r0, [r6, #6]
    ldr r0, [r5, #24]
    str r0, [r6, #8]
    movs r0, #0
    str r0, [r6, #12]
    str r0, [r6, #24]
    ldr r1, [r5, #32]
    strh r1, [r6, #20]
    ldr r1, [r5, #36]
    lsrs r1, #1
    strh r1, [r6, #22]
    strh r1, [r6, #30]
    orr r2, r10, r7             @ MAJORLINKCH as ID, MAJORELINK clear
    strh r2, [r6, #28]
    cmp r7, #0
    bne 2f
    adds r6, #32
    movw r7, #256
    b 1b
2:  str r0, [r8, #12]
    str r6, [r8, #24]
    strh r1, [r8, #22]
    strh r1, [r8, #30]
    sub r0, r6, #32
    movs r1, #64
    ldr r2, =CLEAN
    bl dma_maintain
    eor r0, r10, #24            @ set ESG, clear DREQ
    pop {r4-r7,r10,pc}
.ltorg

dma_handoff:
    ldr r0, =dma_banks
    ldrb r7, [r0, r4]
    cmp r1, #9
    bne 1f
    subs r7, #2
1:  cmp r7, #1
    blo dma_denied
    cmp r7, #2
    bhi dma_denied
    ldr r0, [r5, #16]
    cmp r0, #0
    bne 2f
    ldr r9, [r5, #12]
    b 3f
2:  ldr r9, [r5, #8]
3:  cmp r7, #2
    bne 4f
    add r9, #256
4:  cmp r1, #9
    bne dma_acquire
    cmp r10, r9
    bne dma_denied
    ldr r2, =BOTH
    cmp r0, #0
    it ne
    ldrne r2, =CLEAN
    mov r0, r9
    mov r1, #256
    bl dma_maintain
    bl dma_can_take
    cmp r0, #0
    beq dma_late
    @ RT1060RM 6.4.7.3.1. The terminal descriptor already has DREQ.
    @ Publish the pointer before a single CSR write. DONE suppresses ESG
    @ if the old descriptor retired in the meantime. Never set SERQ here.
    ldr r0, =SG_BASE
    add r0, r0, r4, lsl #6
    cmp r7, #2
    it eq
    addeq r0, #32
    str r0, [r8, #24]
    dsb
    and r1, r10, #0x102
    orr r1, #16
    strh r1, [r8, #28]
    dsb
    ldrh r0, [r8, #28]
    tst r0, #128
    bne dma_late
    tst r0, #16
    bne 2f
    eors r0, r1
    tst r0, #256
    beq dma_late
2:  ldr r0, =EDMA
    ldr r0, [r0, #12]
    tst r0, r6
    beq dma_late
    rsb r7, r7, #3
    ldr r0, =dma_banks
    strb r7, [r0, r4]
    b dma_ok

dma_late:
    ldr r0, =dma_banks
    movs r1, #5
    strb r1, [r0, r4]
    b dma_drain

dma_acquire:
    bl dma_can_take
    cmp r0, #0
    beq dma_denied
    ldr r0, [r5, #16]
    cbnz r0, 1f
    mov r0, r9
    mov r1, #256
    ldr r2, =INVALIDATE
    bl dma_maintain
1:  ldr r0, =dma_banks
    adds r7, #2
    strb r7, [r0, r4]
    mov r0, r9
    b dma_exit

dma_can_take:
    ldr r0, =EDMA
    ldr r1, [r0, #12]
    tst r1, r6
    bne 1f
    movs r0, #0
    bx lr
1:  ldrh r10, [r8, #28]
    ldr r2, [r0, #44]
.ifdef DMA_IRQ
    ldr r3, =dma_latched
    ldr r3, [r3]
    orrs r2, r3
.endif
    mov r0, r7
    mov r1, r10
    mov r3, r6
    b dma_bank

dma_faults:
.ifdef DMA_IRQ
    ldr r12, =dma_latched
    ldr r12, [r12]
    orr r1, r1, r12
.endif
    bx lr
.ltorg
