@ SPDX-License-Identifier: Apache-2.0
@ Fixed plans for a major-loop channel link and PIT-triggered copies.
@ The PIT profile exclusively owns the block. Never assume its input frequency.
.section .gpio_ram,"aw",%nobits
.balign 4
pit_saved: .space 8
.text
.equ PIT, 0x40084000

dma_extra_check:
    ldr r0, [r5, #48]
    cmp r0, #2
    beq dma_link_check
    cmp r0, #1
    bne dma_extra_ok
    cmp r10, #512
    bne dma_extra_fail
    ldr r0, =0x400fc06c
    ldr r0, [r0]
    and r0, #0x3000
    cmp r0, #0x3000
    bne dma_extra_fail
    ldr r0, =PIT
    ldr r1, [r0, #0x108]
    ldr r2, [r0, #0x118]
    orrs r1, r2
    ldr r2, [r0, #0x128]
    orrs r1, r2
    ldr r2, [r0, #0x138]
    orrs r1, r2
    add r0, r0, r4, lsl #4
    ldr r2, [r0, #0x10c]
    orrs r1, r2
    bne dma_extra_fail
    b dma_extra_ok

dma_link_check:
    @ Target 3 must be armed, idle and error-free. Never retrigger a
    @ completed target with incremented source or destination addresses.
    ldr r0, [r7]
    tst r0, #8
    beq dma_extra_fail
    ldrh r0, [r8, #60]
    tst r0, #0xc1
    bne dma_extra_fail
    ldr r0, =EDMA
    ldr r1, [r0, #44]
    ldr r2, [r0, #52]
    orrs r1, r2
    ldr r2, [r0, #12]
    orrs r1, r2
    ldr r2, =dma_latched
    ldr r2, [r2]
    orrs r1, r2
    tst r1, #8
    bne dma_extra_fail
    ldr r0, =dma_modes
    ldrb r0, [r0, #3]
    ldr r1, [sp]              @ caller's saved mode, leaf routine
    cmp r0, r1
    bne dma_extra_fail
dma_extra_ok:
    movs r0, #1
    bx lr
dma_extra_fail:
    movs r0, #0
    bx lr

dma_timer_start:
    ldr r1, =PIT
    ldr r2, =pit_saved
    ldr r3, [r1]
    str r3, [r2]
    bic r3, #2
    str r3, [r1]
    add r1, r1, r4, lsl #4
    ldr r3, [r1, #0x100]
    str r3, [r2, #4]
    movw r3, #23999
    str r3, [r1, #0x100]
    mov r0, r4
    bl dma_trigger
    str r0, [r9]
    dsb
    ldr r1, [r9]
    cmp r0, r1
    bne dma_drain
    ldr r0, =EDMA
    strb r4, [r0, #27]
    dsb
    ldr r0, [r0, #12]
    tst r0, r6
    beq dma_drain
    ldr r1, =PIT
    add r1, r1, r4, lsl #4
    movs r0, #1
    str r0, [r1, #0x108]
    dsb
    ldr r1, [r1, #0x108]
    cmp r0, r1
    bne dma_drain
    b dma_ok

dma_extra_stop:
    ldr r0, [r5, #48]
    cmp r0, #3
    bne 1f
    ldr r0, [r7]
    tst r0, #4
    bne dma_extra_fail
    b dma_extra_ok
1:  cmp r0, #1
    bne dma_extra_ok
    ldr r0, =0x400fc06c
    ldr r0, [r0]
    and r0, #0x3000
    cmp r0, #0x3000
    bne dma_extra_fail
    ldr r0, =PIT
    add r1, r0, r4, lsl #4
    movs r2, #0
    str r2, [r1, #0x108]
    dsb
    ldr r2, [r1, #0x108]
    cmp r2, #0
    bne dma_extra_fail
    movs r2, #1
    str r2, [r1, #0x10c]
    ldr r2, =pit_saved
    ldr r3, [r2, #4]
    str r3, [r1, #0x100]
    ldr r3, [r2]
    str r3, [r0]
    dsb
    b dma_extra_ok
.ltorg
