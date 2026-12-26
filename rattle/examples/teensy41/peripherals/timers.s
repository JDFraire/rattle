@ SPDX-License-Identifier: Apache-2.0
@ Each profile has 32 private bytes. An active physical channel points to
@ one immutable plan. Only the common registry owns clock and pad leases.
.syntax unified
.thumb
.equ PIT_BASE,0x40084000
.equ ISER,0xe000e100
.equ IPR,0xe000e400
.section .gpio_ram,"aw",%nobits
.balign 4
timer_slots: .space PROFILE_COUNT*32
timer_current: .space 22*4
timer_groups: .space 7*8
pit_original: .space 4
.text

.macro entry name,op
.global \name
.thumb_func
\name:
    mov r12,#\op
    b timer_enter
.endm
entry timer_start,1
entry timer_once,2
entry timer_pwm,3
entry timer_stop,4
entry timer_events,5
entry timer_count,6
entry timer_capture,7

timer_enter:
    push {r4-r11,r12,lr}
    mrs r11,primask
    cpsid i
    mov r10,r12
    cmp r0,#PROFILE_COUNT
    bhs timer_no
    mov r8,r2
    mov r9,r3
    ldr r4,=timer_plans
    add r4,r4,r0,lsl #6
    ldr r5,=timer_slots
    add r5,r5,r0,lsl #5
    ldr r2,=owners
    ldr r0,[r2,r0,lsl #2]
    bl resource_permit
    cmp r0,#0
    beq timer_no
    ldr r6,[r4]
    ldr r7,[r4,#16]
    bl timer_clock
    bne timer_no
    ldr r0,[r5]
    cmp r10,#4
    blo timer_arm
    cmp r0,#0
    beq timer_no
    cmp r10,#4
    beq timer_close_hw
    cmp r10,#5
    beq timer_take
    cmp r10,#7
    beq timer_last
    ldr r0,[r4,#4]
    cmp r0,#0
    beq 1f
    cmp r0,#1
    beq 2f
    ldrh r0,[r6,#10]
    b timer_return
1:  ldr r0,[r6,#4]
    b timer_return
2:  ldr r0,[r6,#36]
    b timer_return
timer_last:
    ldr r0,[r5,#8]
    b timer_return
timer_take:
    bl timer_service
    ldr r0,[r5,#4]
    movs r1,#0
    str r1,[r5,#4]
    b timer_return

timer_clock:
    ldr r0,[r4,#24]
    ldr r1,[r4,#28]
    ldr r0,[r0]
    ands r0,r1
    cmp r0,r1
    bne 1f
    ldr r0,[r4,#32]
    cmp r0,#0
    beq 1f
    ldr r0,=0x400fc078
    ldr r0,[r0]
    and r0,#60
    cmp r0,#60
1:  bx lr

timer_arm:
    cmp r0,#0
    bne timer_no
    ldr r2,[r4,#8]
    cmp r10,#2
    bne 1f
    cmp r2,#0
    bne timer_no
1:  cmp r10,#3
    bne 2f
    cmp r2,#2
    bne timer_no
    ldr r0,[r4,#4]
    cmp r0,#2
    bne timer_no
    mov r0,r9
    mov r1,#65536
    bl timer_reload
    cmp r0,#0
    beq timer_no
    str r0,[sp]                  @ high interval, private scratch
    mov r9,#128
    b timer_period
2:  cmp r2,#1
    bne timer_period
    mov r0,r8
    bl timer_edge
    b timer_value
timer_period:
    ldr r2,[r4,#4]
    mov r0,r8
    mvn r1,#0
    cmp r2,#2
    it eq
    moveq r1,#65536
    bl timer_reload
timer_value:
    cmp r0,#0
    beq timer_no
    mov r8,r0
    @ A capture route selected from XBAR or ENET is unavailable.
    ldr r0,[r4,#52]
    cbz r0,1f
    ldr r0,[r0]
    ldr r1,[r4,#56]
    tst r0,r1
    bne timer_no
1:  ldr r0,[r7,#12]
    ldr r0,[r0]
    ldr r1,=IPR
    ldr r2,[r7]
    ldrb r1,[r1,r2]
    mov r2,r9
    bl gpio_share
    cmp r0,#0
    beq timer_no
    ldr r0,[r7,#12]
    ldr r0,[r0]
    cbnz r0,2f
    bl timer_nvic
    ldr r0,[r1]
    ldr r3,[r1,#256]
    orrs r0,r3
    tst r0,r2
    bne timer_no
2:  ldr r0,[r4,#4]
    cmp r0,#1
    beq setup_gpt
    bhi setup_quad
    @ PIT MCR belongs to the first user until the last channel stops.
    ldr r0,[r6,#8]
    ldr r1,[r6,#12]
    orrs r0,r1
    bne timer_no
    ldr r0,[r7,#12]
    ldr r0,[r0]
    cbnz r0,3f
    ldr r0,=PIT_BASE
    ldr r1,[r0]
    ldr r2,=pit_original
    str r1,[r2]
    bic r1,#2
    str r1,[r0]
3:  ldr r0,[r6]
    str r0,[r5,#24]
    str r8,[r6]
    movs r0,#3
    str r0,[r6,#8]
    b timer_publish

setup_gpt:
    ldr r0,[r6]
    ldr r1,[r6,#12]
    orrs r0,r1
    bne timer_no
    movs r0,#64                  @ IPG clock, no prescale
    str r0,[r6]
    orr r0,#0x8000
    str r0,[r6]
    movw r1,#1024
1:  ldr r0,[r6]
    tst r0,#0x8000
    beq 2f
    subs r1,#1
    bne 1b
    b timer_recover
2:  movs r0,#0
    str r0,[r6,#4]
    movs r0,#63
    str r0,[r6,#8]
    movs r0,#66
    str r0,[r6]
    bl timer_pin
    movs r0,#67
    movs r1,#1
    ldr r2,[r4,#8]
    cbz r2,4f
    ldr r3,[r4,#60]
    cmp r2,#1
    bne 3f
    @ Input capture in free-running mode, both capture and rollover IRQs.
    add r2,r3,#2
    lsls r1,r2
    orr r1,#32
    add r2,r3,#7
    lsls r2,#1
    lsl r8,r8,r2
    orr r0,r8
    orr r0,#512
    b 5f
3:  add r2,r3,#3
    str r8,[r6,r2,lsl #2]
    add r2,r3,r3,lsl #1
    adds r2,#17
    movs r3,#1
    lsls r3,r2
    orrs r0,r3                  @ OMn = toggle
4:  str r8,[r6,#16]
5:  str r0,[r6]
    str r1,[r6,#12]
    b timer_publish

setup_quad:
    ldrh r0,[r6,#12]
    ldrh r1,[r6,#14]
    bic r1,#256                 @ INPUT is read-only
    orrs r0,r1
    ldrh r1,[r6,#24]
    orrs r0,r1
    ldrh r1,[r6,#20]
    bic r1,#0x0300              @ UP and OFLAG
    orrs r0,r1
    bne timer_no
    bl timer_pin
    movs r0,#0
    strh r0,[r6,#6]
    strh r0,[r6,#10]
    strh r0,[r6,#22]
    strh r0,[r6,#20]
    movw r0,#0x3020             @ count IPG rising edges, reload on compare
    movw r1,#0x4000
    ldr r2,[r4,#8]
    cbz r2,3f
    cmp r2,#1
    bne 1f
    @ ERR050144: compare 0xffff instead of TOF when counting upwards.
    movw r0,#0x3000
    ldr r2,[r4,#12]
    orr r0,r0,r2,lsl #7
    orr r1,#0x400
    orr r1,r1,r8,lsl #6
    movw r8,#65535
    b 4f
1:  movs r2,#4                  @ force starting level low
    strh r2,[r6,#14]
    orr r1,#1
    cmp r10,#3
    beq 2f
    orr r0,#3
    b 4f
2:  ldr r2,[sp]
    strh r2,[r6,#2]
    orr r0,#4
    b 4f
3:  cmp r10,#2
    it eq
    orreq r0,#64
4:  strh r8,[r6]
    strh r1,[r6,#14]
    bic r1,r6,#0x60
    ldrh r2,[r1,#30]
    str r2,[r5,#24]
    bl timer_bit
    orrs r2,r3
    strh r2,[r1,#30]
    strh r0,[r6,#12]

timer_publish:
    movs r0,#0
    str r0,[r5,#4]
    str r0,[r5,#8]
    cmp r10,#3
    it eq
    moveq r10,#1
    str r10,[r5]
    ldr r0,=timer_current
    ldr r1,[r4,#20]
    str r4,[r0,r1,lsl #2]
    ldr r0,[r7,#12]
    ldr r1,[r0]
    bl timer_bit
    orr r2,r1,r3
    str r2,[r0]
    cbnz r1,1f
    ldr r1,=IPR
    ldr r2,[r7]
    ldrb r3,[r1,r2]
    str r3,[r0,#4]
    strb r9,[r1,r2]
    bl timer_nvic
    dsb
    str r2,[r1]
1:  dsb
    @ Do not release a half-started channel on a failed readback.
    bl timer_nvic
    ldr r0,[r1]
    tst r0,r2
    beq timer_partial
    ldr r0,=IPR
    ldr r1,[r7]
    ldrb r0,[r0,r1]
    cmp r0,r9
    bne timer_partial
    ldr r0,[r4,#32]
    cbz r0,5f
    ldr r0,[r0]
    ldr r1,[r4,#36]
    cmp r0,r1
    bne timer_partial
    ldr r0,[r4,#44]
    cbz r0,5f
    ldr r0,[r0]
    ldr r1,[r4,#48]
    cmp r0,r1
    bne timer_partial
5:
    ldr r0,[r4,#4]
    cmp r0,#1
    beq 2f
    bhi 3f
    ldr r0,[r6,#8]
    cmp r0,#3
    bne timer_partial
    ldr r0,[r6]
    cmp r0,r8
    bne timer_partial
    b timer_yes
2:  ldr r0,[r6]
    tst r0,#1
    beq timer_partial
    ldr r0,[r6,#12]
    cmp r0,#0
    beq timer_partial
    b timer_yes
3:  ldrh r0,[r6,#14]
    tst r0,#0x4000
    beq timer_partial
    ldrh r0,[r6]
    cmp r0,r8
    bne timer_partial
    b timer_yes
timer_recover:
    movs r0,#4
    str r0,[r5]
timer_partial:
    movs r0,#4
    b timer_return
.ltorg

timer_bit:
    ldr r3,[r4,#12]
    movs r12,#1
    lsl r3,r12,r3
    bx lr
timer_nvic:
    ldr r3,[r7]
    lsrs r1,r3,#5
    ldr r2,=ISER
    add r1,r2,r1,lsl #2
    and r3,#31
    movs r2,#1
    lsls r2,r3
    bx lr

timer_pin:
    ldr r0,[r4,#32]
    cbz r0,2f
    ldr r1,[r0]
    str r1,[r5,#12]
    ldr r1,[r4,#40]
    ldr r2,[r1]
    str r2,[r5,#16]
    ldr r2,[r4,#44]
    cbz r2,1f
    ldr r3,[r2]
    str r3,[r5,#20]
    ldr r3,[r4,#48]
    str r3,[r2]
1:  ldr r2,[r4,#8]
    cmp r2,#1
    ite eq
    moveq r2,#0x10000
    movne r2,#0x30
    str r2,[r1]
    ldr r2,[r4,#36]
    str r2,[r0]
    dsb
2:  bx lr

timer_close_hw:
    cmp r0,#4
    bne 1f
    @ GPT reset timeout. No vector or pad was acquired.
    ldr r0,[r6]
    tst r0,#0x8000
    bne timer_partial
    movs r0,#0
    str r0,[r6]
    b timer_clear
1:  bl timer_disable
    cmp r0,#0
    beq timer_partial
    ldr r0,[r4,#4]
    cmp r0,#2
    bne 2f
    bic r1,r6,#0x60
    ldrh r2,[r1,#30]
    bl timer_bit
    bics r2,r3
    ldr r0,[r5,#24]
    ands r0,r3
    orrs r2,r0
    strh r2,[r1,#30]
2:  ldr r0,[r4,#32]
    cbz r0,3f
    ldr r1,[r5,#12]
    str r1,[r0]
    ldr r0,[r4,#40]
    ldr r1,[r5,#16]
    str r1,[r0]
    ldr r0,[r4,#44]
    cbz r0,3f
    ldr r1,[r5,#20]
    str r1,[r0]
3:  ldr r0,=timer_current
    ldr r1,[r4,#20]
    movs r2,#0
    str r2,[r0,r1,lsl #2]
    ldr r0,[r7,#12]
    ldr r1,[r0]
    bl timer_bit
    bics r1,r3
    str r1,[r0]
    bne timer_clear
    bl timer_nvic
    str r2,[r1,#128]
    dsb
    isb
    str r2,[r1,#384]
    ldr r1,[r0,#4]
    ldr r0,=IPR
    ldr r2,[r7]
    strb r1,[r0,r2]
    ldr r0,[r4,#4]
    cbnz r0,timer_clear
    ldr r0,=pit_original
    ldr r1,[r0]
    ldr r0,=PIT_BASE
    str r1,[r0]
timer_clear:
    movs r0,#0
    str r0,[r5]
    str r0,[r5,#4]
    str r0,[r5,#8]
timer_yes:
    movs r0,#1
    b timer_return
timer_no:
    movs r0,#0
timer_return:
    dsb
    msr primask,r11
    pop {r4-r11,r12,pc}

timer_disable:
    ldr r0,[r4,#4]
    movs r1,#0
    cmp r0,#1
    beq 1f
    bhi 2f
    str r1,[r6,#8]
    dsb
    ldr r0,[r6,#8]
    cbnz r0,4f
    movs r0,#1
    str r0,[r6,#12]
    ldr r1,[r5,#24]
    str r1,[r6]
    bx lr
1:  str r1,[r6,#12]
    @ Stop before changing GPT_CLKSRC (RM 52.6.1).
    ldr r2,[r6]
    bic r2,#1
    str r2,[r6]
    dsb
    ldr r2,[r6]
    tst r2,#1
    bne 4f
    str r1,[r6]
    dsb
    ldr r0,[r6]
    ldr r2,[r6,#12]
    orrs r0,r2
    bne 4f
    movs r0,#63
    str r0,[r6,#8]
    b 3f
2:  strh r1,[r6,#12]
    strh r1,[r6,#14]
    strh r1,[r6,#20]
    dsb
    ldrh r0,[r6,#12]
    cbnz r0,4f
    ldrh r0,[r6,#14]
    bic r0,#256
    cbnz r0,4f
3:  movs r0,#1
    bx lr
4:  movs r0,#0
    bx lr
.ltorg

@ Service exactly one armed owner. Return event bits 1 compare, 2 edge,
@ 4 wrap marker, 8 repeated unread event. W1C on PIT/GPT, W0C on TMR.
timer_service:
    push {r7-r9,lr}
    ldr r0,[r5]
    cmp r0,#5                  @ failed one-shot disable, retry without redelivery
    beq service_retry
    cmp r0,#2
    bhi service_done
    ldr r0,[r4,#4]
    cmp r0,#1
    beq service_gpt
    bhi service_quad
    ldr r1,[r6,#8]
    tst r1,#2
    beq service_done
    ldr r0,[r6,#12]
    ands r0,#1
    beq service_done
    str r0,[r6,#12]
    b service_merge
service_gpt:
    ldr r0,[r6,#8]
    ldr r1,[r6,#12]
    movs r2,#1
    ldr r7,[r4,#8]
    cmp r7,#1
    bne 1f
    ldr r7,[r4,#60]
    add r2,r7,#2
    movs r3,#1
    lsl r2,r3,r2
    orr r2,#32
1:  bl timer_hits
    cmp r0,#0
    beq service_done
    tst r0,#24
    beq 2f
    add r7,#6
    ldr r1,[r6,r7,lsl #2]
    str r1,[r5,#8]
2:  str r0,[r6,#8]
    and r1,r0,#1
    tst r0,#24
    it ne
    orrne r1,#2
    tst r0,#32
    it ne
    orrne r1,#4
    mov r0,r1
    b service_merge
service_quad:
    ldrh r7,[r6,#14]
    mov r0,r7
    lsl r1,r7,#1
    mov r2,#0x8000
    ldr r8,[r4,#8]
    cmp r8,#1
    it eq
    orreq r2,#0x800
    bl timer_hits
    cbz r0,service_done
    tst r0,#0x800
    beq 3f
    ldrh r1,[r6,#4]
    str r1,[r5,#8]
3:  orr r7,#0xa800
    bic r7,r0
    strh r7,[r6,#14]
    lsrs r1,r0,#15
    cmp r8,#1
    it eq
    lsleq r1,r1,#2
    tst r0,#0x800
    it ne
    orrne r1,#2
    mov r0,r1
service_merge:
    mov r7,r0
    mov r1,r7
    ldr r0,[r5,#4]
    bl timer_merge
    str r0,[r5,#4]
    mov r1,r7
    ldr r0,[r5]
    bl timer_next
    cmp r0,#3
    bne service_done
service_retry:
    bl timer_disable
    cmp r0,#0
    beq 1f
    movs r0,#3
    str r0,[r5]
    b service_done
1:  movs r0,#5
    str r0,[r5]
    ldr r0,[r5,#4]
    orr r0,#16
    str r0,[r5,#4]
service_done:
    pop {r7-r9,pc}

.macro handler n
.global timer_irq\n
.thumb_func
timer_irq\n:
    ldr r0,=group\n
    b timer_dispatch
.endm
.irp n,0,1,2,3,4,5,6
    handler \n
.endr
timer_dispatch:
    push {r4-r10,lr}
    mrs r10,primask
    cpsid i
    ldr r7,[r0,#4]
    ldr r8,[r0,#8]
    ldr r9,=timer_current
    add r9,r9,r7,lsl #2
1:  ldr r4,[r9],#4
    cbz r4,2f
    bl timer_clock
    bne 2f
    ldr r5,=timer_plans
    sub r5,r4,r5
    ldr r6,=timer_slots
    add r5,r6,r5,lsr #1
    ldr r6,[r4]
    bl timer_service
2:  subs r8,#1
    bne 1b
    dsb
    sev
    msr primask,r10
    pop {r4-r10,pc}
.ltorg

.global timer_boot
.thumb_func
timer_boot:
    bl resource_reset
    movs r4,#0
1:  mov r0,r4
    bl timer_probe
    cbz r0,timer_fail
    mov r5,r0
    ldr r6,=100000
2:  mov r0,r4
    mov r1,r5
    bl timer_events
    cmp r0,#1
    beq 3f
    subs r6,#1
    bne 2b
    b timer_fail
3:  mov r0,r4
    mov r1,r5
    bl timer_close
    cmp r0,#1
    bne timer_fail
    adds r4,#1
    cmp r4,#22
    blo 1b
timer_pass:
    wfe
    b timer_pass
timer_fail:
    b timer_fail
.ltorg
