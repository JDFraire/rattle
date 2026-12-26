@ SPDX-License-Identifier: Apache-2.0
@ No wiring or peripheral requests. Check all 128 words after relinquishing DMA.
    bl resource_boot
    cmp r0, #0
    beq fault
    mov r7, r0
    movs r0, #0
    mov r1, r7
    movs r2, #0
    movs r3, #0
    bl dma_buffer
    movs r4, r0
    beq fault
    movs r0, #0
    mov r1, r7
    movs r2, #0
    movs r3, #1
    bl dma_buffer
    movs r5, r0
    beq fault
    movs r6, #128
    movs r1, #0
1:  str r6, [r4], #4
    str r1, [r5], #4
    subs r6, #1
    bne 1b
    dsb
    mov r0, r7
    bl copy_arm
    cmp r0, #1
    bne fault
    movw r6, #4096
2:  movs r0, #0
    mov r1, r7
    movs r2, #0
    bl dma_poll
    cmp r0, #1
    bne 3f
    subs r6, #1
    bne 2b
3:  mov r4, r0
    movw r6, #256
4:  movs r0, #0
    mov r1, r7
    movs r2, #0
    bl dma_stop
    cmp r0, #1
    beq 5f
    subs r6, #1
    bne 4b
    b fault
5:  cmp r4, #2
    bne fault
    movs r6, #0
6:  adds r6, #1
    ldr r1, [r5, #-4]!
    cmp r6, r1
    bne fault
    cmp r6, #128
    bne 6b
    movs r0, #0
    mov r1, r7
    bl resource_release
    cmp r0, #1
    bne fault
dma_pass:
    wfe
    b dma_pass
