@ SPDX-License-Identifier: Apache-2.0
@ One registry per image. No allocation or waits. Profiles never supply pointers.
.syntax unified
.thumb
.text
.global resource_boot, resource_claim, resource_valid, resource_release
.thumb_func
resource_boot:
    @ Standalone probes hold their sole bundle until reset.
    push {r4, lr}
    bl resource_reset
    movs r0, #0
    bl resource_claim
    pop {r4, pc}
.thumb_func
resource_reset:
    @ Called only at boot, interrupts disabled.
    ldr r0, =gpio_state
    ldr r1, =gpio_state_end
    movs r2, #0
1:  str r2, [r0], #4
    cmp r0, r1
    blo 1b
    bx lr

.macro profile_enter
    push {r4-r8, lr}
    mrs r8, primask
    cpsid i
    cmp r0, #PROFILE_COUNT
    bhs profile_denied
    add r2, r0, r0, lsl #1
    ldr r4, =profiles
    add r4, r4, r2, lsl #2
.endm
.thumb_func
resource_claim:
    profile_enter
    ldmia r4, {r0-r2}
    mov r5, r0
    bl resource_stage
.ifdef WAVE_MANAGED
    cmp r0, #0
    beq profile_denied
.else
    cbz r0, profile_denied
.endif
    mov r1, r5
    bl resource_publish
    b profile_done

.thumb_func
resource_valid:
    profile_enter
    ldr r0, [r4]
    ldr r0, [r0]
    bl resource_permit
    b profile_done

.thumb_func
resource_release:
    @ Caller has quiesced DMA, IRQ sources and pads before returning the lease.
    profile_enter
    mov r5, r1
.ifdef WAVE_MANAGED
    mov r6, r0
    ldr r2, =wave_held
    ldrb r0, [r2, r0]
    bl wave_idle
    cmp r0, #0
    beq profile_denied
    mov r0, r6
    mov r1, r5
.endif
.ifdef TIMER_MANAGED
    ldr r2, =timer_slots
    add r2, r2, r0, lsl #5
    ldr r0, [r2]
    bl timer_release
    cmp r0, #0
    beq profile_denied
    mov r1, r5
.endif
.ifdef DMA_MANAGED
.ifdef DMA_IRQ
    ldr r7, =dma_listeners
    ldr r1, [r7, r0, lsl #2]
.else
    movs r1, #0
.endif
    ldr r7, =dma_busy
    ldr r0, [r7, r0, lsl #2]
    bl dma_releasable
    cmp r0, #0
    beq profile_denied
    mov r1, r5
.endif
    ldr r6, [r4]
    ldr r0, [r6]
    bl resource_permit
    cbz r0, profile_denied
    ldr r0, [r4, #8]
    bl resource_drop
    mov r0, r6
    mov r1, r5
    bl resource_clear
    movs r0, #1
    b profile_done
profile_denied:
    movs r0, #0
profile_done:
    dsb
    msr primask, r8
    pop {r4-r8, pc}

@ Private entry points require PRIMASK. r0 ticket address, r1 zero-terminated
@ list of other ticket addresses, r2 counted list of unique gate indices.
.thumb_func
resource_stage:
    push {r4-r8, lr}
    mov r4, r0
    mov r5, r1
    mov r6, r2
    movs r0, #0
1:  ldr r1, [r5], #4
    cbz r1, 2f
    ldr r1, [r1]
    bl resource_scan
    cmp r0, #0
    beq 1b
2:  mov r1, r0
    ldr r0, [r4]
    ldr r2, =last_ticket
    ldr r2, [r2]
    bl resource_grant
    cbz r0, 5f
    mov r4, r0
    ldrb r7, [r6]
    movs r5, #0
3:  cmp r5, r7
    beq 4f
    adds r5, #1
    ldrb r0, [r6, r5]
    bl gate_acquire
    cmp r0, #0
    bne 3b
    @ Failed gate already unwound. Release exactly the successful prefix.
    mov r0, r6
    subs r1, r5, #1
    bl drop_prefix
    mov r0, r4
    movs r1, #0
    bl resource_finish
    b 5f
4:  mov r0, r4
5:  pop {r4-r8, pc}

.thumb_func
resource_publish:
    push {r4, lr}
    mov r4, r1
    movs r1, #1
    bl resource_finish
    str r0, [r4]
    ldr r1, =last_ticket
    str r0, [r1]
    pop {r4, pc}
.thumb_func
resource_clear:
    push {r4, lr}
    mov r4, r0
    ldr r0, [r4]
    movs r2, #1
    bl resource_revoke
    str r0, [r4]
    pop {r4, pc}
.thumb_func
resource_drop:
    ldrb r1, [r0]
.thumb_func
drop_prefix:
    push {r4-r6, lr}
    mov r4, r0
    mov r5, r1
    cbz r5, 2f
1:  ldrb r0, [r4, r5]
    bl gate_release
    subs r5, #1
    bne 1b
2:  pop {r4-r6, pc}
.ltorg

@ Only the transition 0 -> 1 snapshots the old field. Other clients retain it.
.thumb_func
gate_acquire:
    push {r4-r6, lr}
    ldr r4, =gates
    add r4, r4, r0, lsl #3
    ldr r1, =gate_table
    add r1, r1, r0, lsl #3
    ldrd r5, r6, [r1]
    ldr r0, [r4]
    cbnz r0, 1f
    ldr r1, [r5]
    ands r1, r6
    str r1, [r4, #4]
1:  bl resource_inc
    cbz r0, 3f
    str r0, [r4]
    ldr r0, [r5]
    orrs r0, r6
    str r0, [r5]
    dsb
    ldr r0, [r5]
    ands r0, r6
    cmp r0, r6
    bne 2f
    movs r0, #1
    pop {r4-r6, pc}
2:  bl gate_drop
    movs r0, #0
3:  pop {r4-r6, pc}

.thumb_func
gate_release:
    push {r4-r6, lr}
    ldr r4, =gates
    add r4, r4, r0, lsl #3
    ldr r1, =gate_table
    add r1, r1, r0, lsl #3
    ldrd r5, r6, [r1]
    bl gate_drop
    pop {r4-r6, pc}
.thumb_func
gate_drop:
    push {r7, lr}
    ldr r0, [r4]
    bl resource_dec
    str r0, [r4]
    cbnz r0, 1f
    ldr r0, [r5]
    bics r0, r6
    ldr r1, [r4, #4]
    orrs r0, r1
    str r0, [r5]
    dsb
1:  pop {r7, pc}
.ltorg
