@ SPDX-License-Identifier: Apache-2.0
@ All board I/O is in the linked Rattle functions.
    bl board_init
    movw r4, #65535
1:  bl timer_busy
    cbz r0, 2f
    subs r4, #1
    bne 1b
    b fault
2:  bl timer_start
    movs r7, #0
    bl now_ms
    mov r8, r0
poll:
    bl now_ms
    mov r9, r0
    sub r0, r9, r8
    mov r1, r7
    bl blink
    cmp r0, r7
    beq poll
    mov r7, r0
    mov r8, r9
    bl led
    b poll
