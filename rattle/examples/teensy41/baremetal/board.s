@ SPDX-License-Identifier: Apache-2.0
@ Teensy 4.1, standard unlocked board. The ROM jumps to Thumb code, not VTOR.
.syntax unified
.thumb
.global ivt, vectors, reset

@ i.MX RT1060 FlexSPI NOR block. Winbond 8 MiB, quad I/O read (EBh).
.section .fcb,"a"
.word 0x42464346, 0x56010000, 0, 0x00020101
.org 0x44
.byte 1, 4, 6, 1
.org 0x50
.word 8 * 1024 * 1024
.org 0x80
@ LUT command, address, mode, dummy cycles, data, stop
.hword 0x04eb, 0x0a18, 0x1eff, 0x3204, 0x2601, 0
.org 0x1c0
.word 256, 4096, 1, 0, 65536
.org 0x200

.section .ivt,"a"
ivt:
.word 0x432000d1, reset, 0, 0, boot_data, ivt, 0, 0
boot_data:
.word 0x60000000, image_size, 0

.section .vectors,"a"
vectors:
.word stack_top, reset
.ifdef GPIO_SHARED
.rept 94
.word fault
.endr
.word irq80, irq81, irq82, irq83, irq84, irq85, irq86, irq87
.rept 69
.word fault
.endr
.word irq157, fault, fault
.else
.ifdef GPIO_IRQ
.rept (14 + GPIO_IRQ)
.word fault
.endr
.word gpio_handler
.rept (159 - GPIO_IRQ)
.word fault
.endr
.else
.ifdef RATTLE_DMA
.rept 14
.word fault
.endr
.word dma_irq0, dma_irq1, dma_irq2, dma_irq3, dma_irq4, dma_irq5, dma_irq6, dma_irq7
.word dma_irq8, dma_irq9, dma_irq10, dma_irq11, dma_irq12, dma_irq13, dma_irq14, dma_irq15
.word dma_error_irq
.rept 143
.word fault
.endr
.else
.ifdef RATTLE_TIMERS
.include "out/timer_vectors.s"
.else
.ifdef RATTLE_WAVE
.include "out/wave_vectors.s"
.else
.rept 174
.word fault
.endr
.endif
.endif
.endif
.endif
.endif

.equ VTOR,     0xe000ed08
.equ CCGR0,    0x400fc068
.equ GPR27,    0x400ac06c
.equ B0_03,    0x401f8148
.equ PAD,      0x401f8338
.equ GPIO2,    0x401bc000
.equ GPT1,     0x401ec000
.equ LED,      8
.equ GPT_SWR,  1 << 15
.equ GPT_CFG,  (1 << 10) | (1 << 9) | (5 << 6) | 2

.text
.thumb_func
reset:
    cpsid i
    ldr r0, =stack_top
    msr msp, r0
    movs r0, #0
    msr control, r0
    isb
    ldr r0, =VTOR
    ldr r1, =vectors
    str r1, [r0]
    dsb
    isb

.ifdef RATTLE_TIMERS
    b timer_boot
.else
.ifdef RATTLE_WAVE
    b wave_boot
.else
.ifdef RATTLE_DMA
.ifdef DMA_CACHE
    .include "dma_cache_boot.s"
.endif
    .include "dma_demo.s"
.else
.ifdef GPIO_SHARED
    b shared_reset
.else
.ifdef GPIO_IRQ
    .include "gpio_irq.s"
.else
.ifdef RATTLE_I2S
    bl resource_boot
    cmp r0, #0
    beq fault
    .include "i2s.s"
.else
.ifdef RATTLE_ENET
    bl resource_boot
    cmp r0, #0
    beq fault
    .include "enet.s"
.else
.ifdef RATTLE_IO
    .include "poll.s"
.else
.ifdef RATTLE_UART
    bl resource_boot
    cmp r0, #0
    beq fault
    bl serial_init
1:  bl serial_echo
    b 1b
.else
    @ Gate clocks on without disturbing other modules or FlexSPI.
    ldr r0, =CCGR0
    ldr r1, [r0]
    orr r1, r1, #(3 << 30)         @ GPIO2
    str r1, [r0]
    ldr r1, [r0, #4]
    orr r1, r1, #(15 << 20)        @ GPT1 bus and serial clocks
    str r1, [r0, #4]
    ldr r1, [r0, #16]
    orr r1, r1, #0x3c              @ IOMUXC and GPR
    str r1, [r0, #16]
    dsb

    @ Drive only GPIO2_IO03, preloading low before mux selection.
    ldr r4, =GPIO2
    movs r5, #LED
    str r5, [r4, #0x88]
    ldr r1, [r4, #4]
    orrs r1, r5
    str r1, [r4, #4]
    ldr r0, =GPR27
    ldr r1, [r0]
    bic r1, r1, #LED
    str r1, [r0]
    ldr r0, =PAD
    movs r1, #0x30                 @ DSE=6, slow slew
    str r1, [r0]
    ldr r0, =B0_03
    movs r1, #5
    str r1, [r0]

    @ Reset the timer. Disable first, select clock while stopped.
    ldr r6, =GPT1
    movs r0, #0
    str r0, [r6]
    mov r0, #GPT_SWR
    str r0, [r6]
1:  ldr r0, [r6]
    tst r0, #GPT_SWR
    bne 1b
    movw r0, #GPT_CFG
    str r0, [r6]
    movw r1, #((11 << 12) | 1999)  @ 24 MHz / 12 / 2000 = 1 kHz
    str r1, [r6, #4]
    adds r0, #1
    str r0, [r6]
    movs r7, #0                    @ current level
    ldr r8, [r6, #0x24]            @ timestamp of last change
poll:
    ldr r9, [r6, #0x24]
    sub r0, r9, r8                 @ modulo 2^32
    mov r1, r7
    bl blink
    cmp r0, r7
    beq poll
    mov r7, r0
    mov r8, r9
    cbz r0, low
    str r5, [r4, #0x84]
    b poll
low:
    str r5, [r4, #0x88]
    b poll

.endif
.endif
.endif
.endif
.endif
.endif
.endif
.endif
.endif
.thumb_func
fault:
    b fault
.ltorg
