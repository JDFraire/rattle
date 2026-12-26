@ SPDX-License-Identifier: Apache-2.0
@ Digital loopback, not an audio output. Connect TX pin 7 only to RX pin 8.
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
    ldr r4, =0x20260000
    ldr r5, =0x20260200
    ldr r6, =0x24681357
    movs r1, #0
    movs r2, #128
3:  str r6, [r4], #4
    str r1, [r5], #4
    subs r2, #1
    bne 3b
    dsb
    bl i2s_start
    @ Test pattern is constant. Read only aligned words for this diagnostic.
    @ A successful first pass latches the LED. No inference about later samples.
    ldr r6, =2000000
4:  ldr r4, =0x20260200
    movs r5, #128
5:  ldr r0, [r4], #4
    bl stereo_match
    cmp r0, #1
    bne 6f
    subs r5, #1
    bne 5b
    bl i2s_errors
    cmp r0, #0
    bne fault
    bl pin13_high
    b fault
6:  subs r6, #1
    bne 4b
    b fault
