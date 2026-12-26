@ SPDX-License-Identifier: Apache-2.0
@ Dedicated diagnostic only. The entire combined vector belongs to this image.
.equ irq_offset, 4 * (GPIO_IRQ / 32)
.equ irq_bit, 1 << (GPIO_IRQ % 32)
    ldr r4, =irq_bit
    ldr r0, =(0xe000e180 + irq_offset)   @ ICER
    str r4, [r0]
    dsb
    ldr r0, =(0xe000e400 + GPIO_IRQ)     @ IPR
    movs r1, #0x80
    strb r1, [r0]
    ldr r0, =(0xe000e280 + irq_offset)   @ ICPR
    str r4, [r0]
    dsb
    bl gpio_start
    cmp r0, #1
    beq gpio_ready
    bl gpio_shutdown
    b fault
gpio_ready:
    ldr r0, =(0xe000e100 + irq_offset)   @ ISER
    str r4, [r0]
    movs r0, #0
    msr basepri, r0
    dsb
    isb
    cpsie i
gpio_idle:
    wfi
    b gpio_idle

.thumb_func
gpio_handler:
    push {r4, lr}
    bl gpio_service
    dsb
    pop {r4, pc}

@ Thread mode only. Caller holds this entire vector and both pins.
.global gpio_shutdown
.thumb_func
gpio_shutdown:
    push {r4, lr}
    ldr r4, =irq_bit
    ldr r0, =(0xe000e180 + irq_offset)
    str r4, [r0]
    dsb
    isb
    bl pin2_close
    bl pin13_close
    ldr r0, =(0xe000e280 + irq_offset)
    str r4, [r0]
    dsb
    pop {r4, pc}
