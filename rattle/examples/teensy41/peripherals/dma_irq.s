@ SPDX-License-Identifier: Apache-2.0
@ Reserve an NVIC vector on the first subscription, restore it on the last.
@ The public entry path validated profile, ticket, channel, clock and cache.
.equ DMA_ISER, 0xe000e100
.equ DMA_IPR,  0xe000e400
.section .gpio_ram,"aw",%nobits
.balign 4
dma_listeners: .space PROFILE_COUNT*4
dma_enabled:   .space 4
dma_pending:   .space 4
dma_priority:  .space 16
dma_latched:   .space 4
dma_err_prio:  .space 4
.text
.global dma_listen, dma_unlisten, dma_events
.thumb_func
dma_listen:
    movs r12, #4
    b dma_enter
.thumb_func
dma_unlisten:
    movs r12, #5
    b dma_enter
.thumb_func
dma_events:
    movs r12, #6
    b dma_enter

dma_manage_irq:
    ldr r2, =dma_busy
    sub r2, r7, r2
    ldr r3, =dma_listeners
    add r3, r3, r2
    cmp r1, #6
    beq dma_consume
    tst r0, r6
    bne dma_denied
    mov r7, r3
    and r8, r4, #15
    movs r9, #1
    lsl r9, r9, r8
    orr r5, r9, r9, lsl #16
    cmp r1, #5
    beq dma_detach
    ldr r0, [r7]
    tst r0, r6
    bne dma_denied
    ldr r0, =dma_enabled
    ldr r0, [r0]
    ands r0, r5
    ldr r1, =DMA_IPR
    ldrb r1, [r1, r8]
    mov r2, r10
    bl gpio_share
    cmp r0, #0
    beq dma_denied
    ldr r0, =dma_enabled
    ldr r1, [r0]
    tst r1, r5
    bne 1f
    ldr r2, =DMA_ISER
    ldr r3, [r2]
    tst r3, r9
    bne dma_denied
    ldr r3, [r2, #256]
    tst r3, r9
    bne dma_denied
    ldr r3, =EDMA
    ldr r3, [r3, #36]
    tst r3, r5
    bne dma_denied
    cmp r1, #0
    bne 2f
    @ First subscriber also acquires the shared error vector.
    ldr r2, =EDMA
    ldr r3, [r2, #20]
    cmp r3, #0
    bne dma_denied
    ldr r2, =DMA_ISER
    ldr r3, [r2]
    tst r3, #65536
    bne dma_denied
    ldr r3, [r2, #256]
    tst r3, #65536
    bne dma_denied
    ldr r2, =DMA_IPR
    ldrb r3, [r2, #16]
    ldr r12, =dma_err_prio
    strb r3, [r12]
    movs r3, #128
    strb r3, [r2, #16]
    ldr r2, =DMA_ISER
    mov r3, #65536
    str r3, [r2]
2:  ldr r2, =DMA_IPR
    ldrb r3, [r2, r8]
    strb r10, [r2, r8]
    ldr r2, =dma_priority
    strb r3, [r2, r8]
    dsb
    ldr r2, =DMA_ISER
    str r9, [r2]
1:  orrs r1, r6
    str r1, [r0]
    ldr r1, [r7]
    orrs r1, r6
    str r1, [r7]
    b dma_ok

dma_detach:
    ldr r0, [r7]
    tst r0, r6
    beq dma_denied
    bics r0, r6
    str r0, [r7]
    ldr r0, =dma_pending
    ldr r1, [r0]
    bics r1, r6
    str r1, [r0]
    ldr r0, =dma_enabled
    ldr r1, [r0]
    bics r1, r6
    str r1, [r0]
    tst r1, r5
    bne dma_ok
    ldr r0, =DMA_ISER
    str r9, [r0, #128]
    dsb
    isb
    str r9, [r0, #384]
    ldr r0, =dma_priority
    ldrb r1, [r0, r8]
    ldr r0, =DMA_IPR
    strb r1, [r0, r8]
    ldr r0, =dma_enabled
    ldr r1, [r0]
    cmp r1, #0
    bne dma_ok
    ldr r0, =DMA_ISER
    mov r1, #65536
    str r1, [r0, #128]
    dsb
    isb
    str r1, [r0, #384]
    ldr r0, =dma_err_prio
    ldrb r1, [r0]
    ldr r0, =DMA_IPR
    strb r1, [r0, #16]
    b dma_ok

dma_consume:
    ldr r0, [r3]
    tst r0, r6
    beq dma_denied
    ldr r0, =dma_pending
    ldr r1, [r0]
    tst r1, r6
    beq dma_denied
    bics r1, r6
    str r1, [r0]
    b dma_ok
.ltorg

.macro dma_pair n
.global dma_irq\n
.thumb_func
dma_irq\n:
    movs r2, #1
    lsls r2, r2, #\n
    b dma_dispatch
.endm
.irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    dma_pair \n
.endr

dma_dispatch:
    push {r4-r6, lr}
    mrs r4, primask
    cpsid i
    orr r2, r2, r2, lsl #16
    ldr r5, =EDMA
    ldr r0, [r5, #36]
    ldr r1, =dma_enabled
    ldr r1, [r1]
    bl dma_hits
    cbz r0, 2f
    ldr r1, =dma_pending
    ldr r2, [r1]
    orrs r2, r0
    str r2, [r1]
1:  rbit r1, r0
    clz r1, r1
    strb r1, [r5, #31]
    subs r1, r0, #1
    ands r0, r1
    bne 1b
2:  dsb
    sev
    msr primask, r4
    pop {r4-r6, pc}
.ltorg

@ The error flag survives IRQ acknowledgement and is consumed only by
@ dma_stop. Disable only faulting EEI bits so the vector cannot livelock.
.global dma_error_irq
.thumb_func
dma_error_irq:
    push {r4-r6, lr}
    mrs r4, primask
    cpsid i
    ldr r5, =EDMA
    ldr r0, [r5, #44]
    ldr r1, =dma_enabled
    ldr r1, [r1]
    ldr r2, [r5, #20]
    bl dma_hits
    cbz r0, 2f
    ldr r1, =dma_latched
    ldr r2, [r1]
    orrs r2, r0
    str r2, [r1]
    ldr r1, =dma_pending
    ldr r2, [r1]
    orrs r2, r0
    str r2, [r1]
1:  rbit r1, r0
    clz r1, r1
    strb r1, [r5, #24]
    subs r1, r0, #1
    ands r0, r1
    bne 1b
2:  dsb
    sev
    msr primask, r4
    pop {r4-r6, pc}
.ltorg
