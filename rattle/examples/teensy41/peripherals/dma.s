@ SPDX-License-Identifier: Apache-2.0
@ Private register adapter. Public arguments are indexes, never raw addresses.
.syntax unified
.thumb
.text
.equ EDMA, 0x400e8000
.equ TCD,  0x400e9000
.equ MUX,  0x400ec000
.global dma_start, dma_poll, dma_stop, dma_buffer
.thumb_func
dma_start:
    movs r12, #0
    b dma_enter
.thumb_func
dma_poll:
    movs r12, #1
    b dma_enter
.thumb_func
dma_stop:
    movs r12, #2
    b dma_enter
.thumb_func
dma_buffer:
    movs r12, #3
dma_enter:
    push {r4-r11,r12,lr}
    mrs r11, primask
    cpsid i
    cmp r0, #PROFILE_COUNT
    bhs dma_denied
    cmp r2, #32
    bhs dma_denied
    mov r4, r2
    mov r10, r3
    ldr r7, =dma_busy
    add r7, r7, r0, lsl #2
    ldr r5, =dma_plans
    ldr r5, [r5, r0, lsl #2]
    ldr r3, =owners
    ldr r0, [r3, r0, lsl #2]
1:  ldr r3, [r5]
    cmp r3, #255
    beq dma_denied
    cmp r3, r4
    beq 2f
    adds r5, #48
    b 1b
2:  bl dma_permit
    cmp r0, #0
    beq dma_denied
    ldr r0, =0xe000ed14
    ldr r0, [r0]
    ldr r1, =0x400fc07c
    ldr r1, [r1]
    bl dma_cache_ok
    cmp r0, #0
    beq dma_denied
    movs r6, #1
    lsls r6, r6, r4
    ldr r8, =TCD
    add r8, r8, r4, lsl #5
    ldr r9, =MUX
    add r9, r9, r4, lsl #2
    ldr r1, [sp, #32]
    ldr r0, [r7]
.ifdef DMA_IRQ
    cmp r1, #4
    bhs dma_manage_irq
.endif
    tst r0, r6
    bne dma_in_flight
    cmp r1, #3
    beq dma_pointer
    cmp r1, #0
    bne dma_denied
    mov r0, r10
    ldr r1, [r5, #4]
    bl dma_length
    cmp r0, #0
    beq dma_denied
    @ Reject foreign, stale or pending work before modifying any register.
    ldr r0, =EDMA
    ldr r1, [r0]
    tst r1, #0x20
    bne dma_denied
    ldr r1, [r0, #12]
    ldr r2, [r0, #20]
    orrs r1, r2
    ldr r2, [r0, #36]
    orrs r1, r2
    ldr r2, [r0, #44]
    orrs r1, r2
    ldr r2, [r0, #52]
    orrs r1, r2
    mov r2, r6
    ldr r3, [r9]
    ldrh r0, [r8, #28]
    bl dma_quiet
    cmp r0, #0
    beq dma_denied
    ldr r0, [r5, #4]
    cbz r0, dma_program
    @ RT1060RM 5.6.1.2.2 includes disabled peers with a retained SOURCE.
    ldr r1, =MUX
    movs r2, #32
1:  ldr r3, [r1], #4
    and r3, r3, #127
    cmp r0, r3
    beq dma_denied
    subs r2, #1
    bne 1b

dma_program:
    ldr r0, [r7]
    orrs r0, r6
    str r0, [r7]
    ldr r0, =EDMA
    strb r4, [r0, #26]     @ CERQ
    strb r4, [r0, #28]     @ CDNE
    dsb
    ldr r0, [r5, #8]
    str r0, [r8]
    ldr r0, [r5, #16]
    strh r0, [r8, #4]
    ldr r0, [r5, #20]
    strh r0, [r8, #6]
    ldr r0, [r5, #24]
    cmp r0, #0
    it eq
    moveq r0, r10
    str r0, [r8, #8]
    ldr r0, [r5, #28]
    str r0, [r8, #12]
    ldr r0, [r5, #12]
    str r0, [r8, #16]
    ldr r0, [r5, #32]
    strh r0, [r8, #20]
    ldr r0, [r5, #36]
    strh r0, [r8, #22]
    strh r0, [r8, #30]
    ldr r0, [r5, #40]
    str r0, [r8, #24]
    ldr r0, [r5, #44]
.ifdef DMA_IRQ
    ldr r1, =dma_enabled
    ldr r1, [r1]
    tst r1, r6
    it ne
    orrne r0, r0, #2
.endif
    strh r0, [r8, #28]
    dsb
    ldr r0, [r5, #4]
    bl dma_route
    ldr r1, =EDMA
    cbz r0, 1f
    str r0, [r9]
    dsb
    ldr r2, [r9]
    cmp r0, r2
    bne dma_drain
    strb r4, [r1, #27]     @ SERQ after the complete TCD and routing
    dsb
    ldr r2, [r1, #12]
    tst r2, r6
    bne dma_ok
    @ DREQ may already have cleared ERQ on a short hardware transfer.
    ldrh r2, [r8, #28]
    tst r2, #128
    beq dma_drain
    b dma_ok
1:  strb r4, [r1, #29]     @ SSRT, one minor loop for a memory copy
    b dma_ok
.ltorg

dma_pointer:
    @ Memory side only. No FIFO address is handed to a caller.
    cmp r10, #1
    bhi dma_denied
    ldr r0, =EDMA
    ldr r1, [r0, #12]
    ldr r2, [r0, #52]
    orrs r1, r2
    mov r2, r6
    ldr r3, [r9]
    ldrh r0, [r8, #28]
    bl dma_quiet
    cmp r0, #0
    beq dma_denied
    add r1, r5, r10, lsl #2
    ldr r0, [r1, #8]
    lsrs r1, r0, #28
    cmp r1, #2
    bne dma_denied
    b dma_exit

dma_in_flight:
    cmp r1, #2
    beq dma_cancel
    cmp r1, #1
    bne dma_denied
    ldr r0, =EDMA
    ldrh r1, [r8, #28]
    ldr r2, [r5, #44]
    @ Cyclic TX never returns buffer ownership at a major-loop boundary.
    cmp r2, #0
    it eq
    biceq r1, r1, #128
    mov r2, r6
    mov r3, r0
    mov r0, r1
    ldr r1, [r3, #44]
    bl dma_result
    b dma_exit

dma_cancel:
    @ No CR[CX], HALT or global clears. Disconnect this request only.
    ldr r0, =EDMA
    strb r4, [r0, #26]
    dsb
    ldr r1, [r9]
    bic r1, r1, #0x80000000
    str r1, [r9]
    dsb
    ldr r1, [r9]
    tst r1, #0x80000000
    bne dma_drain
    movs r1, #0
    str r1, [r9]
    dsb
    ldr r1, [r0, #12]
    ldr r2, [r0, #52]
    orrs r1, r2
    mov r2, r6
    ldr r3, [r9]
    ldrh r0, [r8, #28]
    bl dma_quiet
    cbz r0, dma_drain
    ldr r0, =EDMA
    ldr r10, [r0, #44]     @ Report even a late error to the caller.
    strb r4, [r0, #30]     @ CERR
    strb r4, [r0, #31]     @ CINT
    strb r4, [r0, #28]     @ CDNE
    dsb
    ldr r1, [r0, #44]
    ldr r2, [r0, #36]
    orrs r1, r2
    tst r1, r6
    bne dma_drain
    ldrh r0, [r8, #28]
    tst r0, #0xc1
    bne dma_drain
.ifdef DMA_IRQ
    @ Closing a transfer discards any unread notification from that transfer.
    ldr r0, =dma_pending
    ldr r1, [r0]
    bics r1, r6
    str r1, [r0]
.endif
    ldr r0, [r7]
    bics r0, r6
    str r0, [r7]
    tst r10, r6
    beq dma_ok
    movs r0, #3
    b dma_exit
dma_ok:
    movs r0, #1
    b dma_exit
dma_denied:
    movs r0, #0
    b dma_exit
dma_drain:
    movs r0, #4
dma_exit:
    dsb
    msr primask, r11
    pop {r4-r11,r12,pc}
.ltorg
