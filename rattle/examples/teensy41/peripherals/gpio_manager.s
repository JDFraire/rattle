@ SPDX-License-Identifier: Apache-2.0
@ One privileged manager per image. Rattle provides the policies, application
@ and pad drivers. This bridge owns PRIMASK, the vector table and indexed RAM.
.syntax unified
.thumb
.section .gpio_ram,"aw",%nobits
.balign 4
slots:       .space 55*16     @ ticket, route, subscription (0 or 1), count
gates:       .space 5*8       @ users, original fields
banks:       .space 8*8       @ subscribers, level sources
vectors_ram: .space 9*8       @ users, original priority
last_ticket: .space 4
.if (banks-slots+64) >= 1024
.error "bank pointer outside slot page"
.endif
.if ((banks-slots+40) % 32)
.error "IRQ 157 expects the first post-increment bank address aligned to 32"
.endif
.text
.equ ISER, 0xe000e100
.equ IPR,  0xe000e400

@ Preserve the caller's PRIMASK, even inside an already masked region.
@ r4 slot, r5 route, r6/r7 args, r8 bank, r9 vector, r10 IRQ, r11 PRIMASK.
.macro enter failure=denied
    push {r4-r11,r12,lr}
    mrs r11, primask
    cpsid i
    cmp r0, #55
    bhs \failure
    ldr r4, =slots
    add r4, r4, r0, lsl #4
    mov r6, r2
    mov r7, r3
.endm

.macro authorized failure=denied
    enter \failure
    ldr r0, [r4]
    bl gpio_permit
    cmp r0, #0
    beq \failure
    ldr r5, [r4, #4]
.endm

.macro invoke offset
    ldr r3, [r5, #\offset]
    blx r3
.endm

@ claim(pin, fast, mode) -> ticket or zero. A slot covers BOTH routes.
.global gpio_claim
.thumb_func
gpio_claim:
    enter
    cmp r1, #1
    bhi denied
    ldr r5, =pin_table
    ldr r5, [r5, r0, lsl #2]
    cmp r5, #0
    beq denied
    cmp r1, #0
    it ne
    addne r5, #48
    ldr r0, [r4]
    ldr r1, =last_ticket
    ldr r1, [r1]
    adds r1, #1
    mov r2, r6
    bl gpio_grant
    cmp r0, #0
    beq denied
    mov r7, r0
    @ Always own the IOMUXC pair. Only the normal route needs a CCGR gate.
    movs r0, #0
    bl gate_acquire
    cbz r0, claim_failed
    ldr r0, [r5, #32]
    cmp r0, #4
    bhs check_route
    ldr r0, [r5, #36]
    bl gate_acquire
    cbz r0, claim_mux_only
check_route:
    @ Do not steal an enabled interrupt or an already driven pad. Avoid
    @ reading an unclocked normal alias when opening the fast route.
    ldr r0, [r5, #40]
    bl pad_busy
    cbnz r0, claim_rollback
    ldr r0, [r5, #32]
    cmp r0, #4
    blo check_other
    ldr r0, [r5, #36]
    ldr r1, =gate_table
    add r1, r1, r0, lsl #3
    ldrd r2, r3, [r1]
    ldr r2, [r2]
    tst r2, r3
    beq open_route
check_other:
    ldr r0, [r5, #44]
    bl pad_busy
    cbnz r0, claim_rollback
open_route:
    mov r0, r6
    invoke 0
    cbz r0, claim_rollback
    str r7, [r4]
    str r5, [r4, #4]
    ldr r1, =last_ticket
    str r7, [r1]
    mov r0, r7
    b done
claim_rollback:
    bl release_gates
    b denied
claim_mux_only:
    movs r0, #0
    bl gate_release
claim_failed:
    b denied
.thumb_func
pad_busy:
    ldr r1, [r0, #4]
    ldr r2, [r0, #20]
    orrs r1, r2
    ldr r0, [r5, #28]
    ands r0, r1
    bx lr

@ CCGR fields are shared. Snapshot only our bits, restore on last release.
.thumb_func
gate_acquire:
    ldr r1, =gates
    add r1, r1, r0, lsl #3
    ldr r2, =gate_table
    add r2, r2, r0, lsl #3
    ldrd r2, r3, [r2]
    ldr r0, [r1]
    cbnz r0, gate_increment
    ldr r12, [r2]
    and r12, r12, r3
    str r12, [r1, #4]
gate_increment:
    adds r0, #1
    str r0, [r1]
    ldr r0, [r2]
    orrs r0, r3
    str r0, [r2]
    dsb
    ldr r0, [r2]
    ands r0, r3
    cmp r0, r3
    bne gate_failed
    movs r0, #1
    bx lr
gate_failed:
    @ Drop the failed reference here. The outer claim unwinds the other gate.
    push {r4, lr}
    bl gate_drop
    movs r0, #0
    pop {r4, pc}

.thumb_func
release_gates:
    push {r4, lr}
    ldr r0, [r5, #32]
    cmp r0, #4
    bhs drop_mux
    ldr r0, [r5, #36]
    bl gate_release
drop_mux:
    movs r0, #0
    bl gate_release
    pop {r4, pc}
.thumb_func
gate_release:
    ldr r1, =gates
    add r1, r1, r0, lsl #3
    ldr r2, =gate_table
    add r2, r2, r0, lsl #3
    ldrd r2, r3, [r2]
.thumb_func
gate_drop:
    ldr r0, [r1]
    subs r0, #1
    str r0, [r1]
    bne gate_done
    ldr r0, [r2]
    bics r0, r3
    ldr r3, [r1, #4]
    orrs r0, r3
    str r0, [r2]
    dsb
gate_done:
    bx lr

.global gpio_get, gpio_put, gpio_events
.thumb_func
gpio_get:
    authorized bad_read
    invoke 8
    b done
bad_read:
    movs r0, #2
    b done
.thumb_func
gpio_put:
    authorized
    mov r0, r6
    invoke 12
    b done
.thumb_func
gpio_events:
    authorized bad_events
    ldr r0, [r4, #12]
    movs r1, #0
    str r1, [r4, #12]
    b done

@ NVIC address and bit for the current IRQ. Offsets relative to ISER.
.macro nvic offset
    ldr r1, =(ISER+\offset)
    lsr r2, r10, #5
    add r1, r1, r2, lsl #2
    and r2, r10, #31
    movs r3, #1
    lsls r3, r3, r2
.endm
.macro locate
    ldr r10, [r5, #24]
    ldr r8, =banks
    ldr r0, [r5, #32]
    add r8, r8, r0, lsl #3
    sub r0, r10, #80
    cmp r10, #157
    it eq
    moveq r0, #8
    ldr r9, =vectors_ram
    add r9, r9, r0, lsl #3
.endm

.global gpio_listen
.thumb_func
gpio_listen:
    authorized
    ldr r0, [r4, #8]
    cmp r0, #0
    bne denied
    cmp r6, #4
    bhi denied
    locate
    ldr r0, [r9]
    ldr r1, =IPR
    ldrb r1, [r1, r10]
    mov r2, r7
    bl gpio_share
    cmp r0, #0
    beq denied
    ldr r0, [r9]
    cbnz r0, subscribe
    @ Reject externally enabled or pending vectors, never clear foreign work.
    nvic 0
    ldr r2, [r1]
    tst r2, r3
    bne denied
    ldr r2, [r1, #256]
    tst r2, r3
    bne denied
    bl vector_busy
    cmp r0, #0
    bne denied
subscribe:
    mov r0, r6
    invoke 16
    cmp r0, #0
    beq denied
    ldr r1, [r5, #28]
    ldr r0, [r8]
    orrs r0, r1
    str r0, [r8]
    cmp r6, #2
    bhs edge_mode
    ldr r0, [r8, #4]
    orrs r0, r1
    str r0, [r8, #4]
edge_mode:
    movs r0, #1
    str r0, [r4, #8]
    ldr r0, [r9]
    adds r0, #1
    str r0, [r9]
    cmp r0, #1
    bne accepted
    ldr r1, =IPR
    ldrb r0, [r1, r10]
    str r0, [r9, #4]
    strb r7, [r1, r10]
    dsb
    nvic 0
    str r3, [r1]
    b accepted

@ First subscriber must own the combined line. The opposite half is independent.
.thumb_func
vector_busy:
    cmp r10, #157
    beq fast_busy
    ldr r0, [r5, #40]
    ldr r0, [r0, #20]
    tst r10, #1
    ite eq
    uxtheq r0, r0
    lsrne r0, r0, #16
    bx lr
fast_busy:
    ldr r1, =bank_bases+16
    movs r2, #4
1:  ldr r0, [r1], #4
    ldr r0, [r0, #20]
    cbnz r0, 2f
    subs r2, #1
    bne 1b
2:  bx lr

.global gpio_unlisten, gpio_release
.thumb_func
gpio_unlisten:
    authorized
    ldr r0, [r4, #8]
    cmp r0, #0
    beq denied
    invoke 20
    cmp r0, #0
    beq denied
    bl detach
    b accepted
.thumb_func
gpio_release:
    authorized
    invoke 4
    cmp r0, #0
    beq denied
    ldr r0, [r4, #8]
    cbz r0, free_slot
    bl detach
free_slot:
    bl release_gates
    movs r0, #0
    str r0, [r4]
    str r0, [r4, #4]
    b accepted
.thumb_func
detach:
    locate
    movs r0, #0
    str r0, [r4, #8]
    str r0, [r4, #12]
    ldr r1, [r5, #28]
    ldrd r2, r3, [r8]
    bics r2, r1
    bics r3, r1
    strd r2, r3, [r8]
    ldr r0, [r9]
    subs r0, #1
    str r0, [r9]
    bne 1f
    nvic 128
    str r3, [r1]
    dsb
    isb
    str r3, [r1, #256]
    ldr r1, =IPR
    ldr r0, [r9, #4]
    strb r0, [r1, r10]
1:  bx lr

bad_events:
    mov r0, #-1
    b done
denied:
    movs r0, #0
    b done
accepted:
    movs r0, #1
done:
    dsb
    msr primask, r11
    pop {r4-r11,r12,pc}
.ltorg

@ Normal IRQs are split into halves. The fast vector spans four whole banks.
.macro combined number, bank, upper
.global irq\number
.thumb_func
irq\number:
    movs r0, #\bank
    movw r1, #65535
    .if \upper
    lsls r1, r1, #16
    .endif
    b normal_dispatch
.endm
combined 80, 0, 0
combined 81, 0, 1
combined 82, 1, 0
combined 83, 1, 1
combined 84, 2, 0
combined 85, 2, 1
combined 86, 3, 0
combined 87, 3, 1
@ Each nonempty bank gets a single bounded pass, with no callback under PRIMASK.
.macro irq_enter
    push {r4-r7}
    mrs r4, primask
    cpsid i
.endm
.macro irq_return
    dsb
    sev
    msr primask, r4
    pop {r4-r7}
    bx lr
.endm

@ r5 points at the bank state, r6 at GPIO and r7 at a bank's pin map.
.macro service end, state
    ldr r0, [r6, #24]
    ldr r1, [r6, #20]
@hits@
    beq \end
    .ifc \state,fast
    ands r3, r0
    .else
    ldr r2, [\state, #4]
    ands r2, r0
    .endif
    beq 1f
    .ifc \state,fast
    bics r1, r3
    .else
    bics r1, r2
    .endif
    str r1, [r6, #20]
    dsb
1:  str r0, [r6, #24]
    dsb
    .ifc \state,fast
    @ Same 1 KiB page as the postincrement fast bank pointer, aligned slots.
    bic r3, r5, #0x3fc
    .else
    ldr r3, =slots
    .endif
2:  rbit r1, r0
    clz r1, r1
    ldrb r1, [r7, r1]
    add r1, r3, r1, lsl #4
    ldr r2, [r1, #12]
    @ Saturate at 0xfffffffe. The next value is reserved for invalid tickets.
    adds r2, #2
    beq 3f
    subs r2, #1
    str r2, [r1, #12]
3:  subs r1, r0, #1
    ands r0, r1
    bne 2b
.endm

normal_dispatch:
    irq_enter
    ldr r5, =banks
    add r5, r5, r0, lsl #3
    ldr r2, [r5]
    ands r2, r1
    beq normal_done
    ldr r6, =bank_bases
    ldr r6, [r6, r0, lsl #2]
    ldr r7, =pin_numbers
    add r7, r7, r0, lsl #5
    service normal_done, r5
normal_done:
    irq_return
.ltorg

.macro fast_bank
    ldmia r5!, {r2,r3}
    cbz r2, 4f
    bl fast_service
4:
.endm
.global irq157
.thumb_func
irq157:
    push {r5-r7,lr}
    mrs r12, primask
    cpsid i
    ldr r5, =banks+32
    fast_bank
    fast_bank
    fast_bank
    fast_bank
    dsb
    sev
    msr primask, r12
    pop {r5-r7,pc}
.thumb_func
fast_service:
    @ Index is bits 4:3 of the postincrement address (checked above).
    ubfx r1, r5, #3, #2
    mov.w r6, #0x42000000
    add r6, r6, r1, lsl #14
    adr.n r7, pin_numbers
    add r7, r7, r1, lsl #5
    service fast_done, fast
fast_done:
    bx lr
.ltorg
irq157_end:
@pin_numbers@

@ Dedicated shared-vector demo. Startup is the only place that clears tickets.
.global shared_reset
.thumb_func
shared_reset:
    ldr r0, =gpio_state
    ldr r1, =gpio_state_end
    movs r2, #0
1:  str r2, [r0], #4
    cmp r0, r1
    blo 1b
    msr basepri, r2
    movs r0, #13
    movs r1, #1
    movs r2, #3
    bl gpio_claim
    movs r6, r0
    beq shared_fault
    movs r0, #2
    movs r1, #1
    movs r2, #1
    bl gpio_claim
    movs r4, r0
    beq undo_led
    movs r0, #0
    movs r1, #1
    movs r2, #1
    bl gpio_claim
    movs r5, r0
    beq undo_a
    movs r0, #2
    mov r1, r4
    movs r2, #4
    movs r3, #128
    bl gpio_listen
    cbz r0, undo_b
    movs r0, #0
    mov r1, r5
    movs r2, #4
    movs r3, #128
    bl gpio_listen
    cbz r0, undo_b
    cpsie i
shared_poll:
    mov r0, r4
    mov r1, r5
    mov r2, r6
    bl gpio_tick
    cbz r0, undo_b
shared_idle:
    wfe
    b shared_poll
undo_b:
    movs r0, #0
    mov r1, r5
    bl gpio_release
undo_a:
    movs r0, #2
    mov r1, r4
    bl gpio_release
undo_led:
    movs r0, #13
    mov r1, r6
    bl gpio_release
shared_fault:
    cpsid i
    b shared_fault
.ltorg
