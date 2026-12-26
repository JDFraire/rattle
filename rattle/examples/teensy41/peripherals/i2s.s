@ SPDX-License-Identifier: Apache-2.0
@ Digital loopback, not an audio output. Connect TX pin 7 only to RX pin 8.
    mov r7, r0
    bl pin13_output
    movw r0, #RATE
    bl i2s_pll
    cmp r0, #1
    bne fault
    ldr r4, =500000
1:  bl i2s_locked
    cbnz r0, 2f
    subs r4, #1
    bne 1b
    b fault
2:  movw r0, #RATE
    bl i2s_root
    cmp r0, #1
    bne fault
    bl i2s_pins
    bl i2s_format
    @ 128 stereo frames, two signed 16-bit samples in little-endian order.
    movs r0, #0
    mov r1, r7
    movs r2, #0
    movs r3, #0
    bl dma_buffer
    movs r4, r0
    beq fault
    movs r0, #0
    mov r1, r7
    movs r2, #1
    movs r3, #1
    bl dma_buffer
    movs r5, r0
    beq fault
    mov r8, r5
    ldr r6, =0x24681357
    movs r1, #0
    movs r2, #128
3:  str r6, [r4], #4
    str r1, [r5], #4
    subs r2, #1
    bne 3b
    dsb
    mov r0, r7
 .ifdef STREAM
    bl audio_stream_arm
 .else
    bl audio_arm
 .endif
    cmp r0, #1
    bne audio_failed
    bl i2s_start
 .ifdef STREAM
    @ Service TX and RX independently. RX admission requires the terminal
    @ descriptor of the other bank, so no late CPU can lose ownership.
    movs r5, #32
stream_wait:
    ldr r6, =100000
stream_service:
    bl i2s_errors
    cmp r0, #0
    bne audio_failed
    movs r0, #0
    mov r1, r7
    movs r2, #0
    bl dma_take
    cbz r0, stream_rx
    mov r3, r0
    movs r0, #0
    mov r1, r7
    movs r2, #0
    bl dma_submit
    cmp r0, #1
    bne audio_failed
stream_rx:
    movs r0, #0
    mov r1, r7
    movs r2, #1
    bl dma_take
    cbnz r0, stream_read
    .irp ch,0,1
    movs r0, #0
    mov r1, r7
    movs r2, #\ch
    bl dma_poll
    cmp r0, #1
    bne audio_failed
    .endr
    subs r6, #1
    bne stream_service
    b audio_failed
stream_read:
    mov r4, r0
    mov r8, r0
    movs r6, #64
1:  ldr r0, [r4], #4
    bl stereo_match
    cmp r0, #1
    bne audio_failed
    subs r6, #1
    bne 1b
    movs r0, #0
    mov r1, r7
    movs r2, #1
    mov r3, r8
    bl dma_submit
    cmp r0, #1
    bne audio_failed
    subs r5, #1
    bne stream_wait
    b audio_complete
 .else
    ldr r6, =100000
4:  movs r0, #0
    mov r1, r7
    movs r2, #1
    bl dma_poll
    cmp r0, #2
    beq audio_complete
    cmp r0, #1
    bne audio_failed
    bl i2s_errors
    cmp r0, #0
    bne audio_failed
    subs r6, #1
    bne 4b
 .endif
audio_failed:
    movs r4, #1
    b audio_shutdown
audio_complete:
    bl i2s_errors
    mov r4, r0
audio_shutdown:
    bl i2s_stop
    movw r6, #256
5:  mov r0, r7
    bl audio_drain
    cmp r0, #3
    it eq
    moveq r4, #1
    cmp r0, #1
    beq 6f
    subs r6, #1
    bne 5b
    b fault
6:  cmp r4, #0
    bne fault
 .ifndef STREAM
    @ Revalidate the RX lease. Refuse to inspect memory still owned by DMA.
    movs r0, #0
    mov r1, r7
    movs r2, #1
    movs r3, #1
    bl dma_buffer
    cmp r0, r8
    bne fault
    mov r4, r0
    movs r5, #128
7:  ldr r0, [r4], #4
    bl stereo_match
    cmp r0, #1
    bne fault
    subs r5, #1
    bne 7b
 .endif
    bl pin13_high
    b fault
