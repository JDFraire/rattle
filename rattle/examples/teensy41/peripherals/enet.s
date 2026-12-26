@ SPDX-License-Identifier: Apache-2.0
@ Standalone PHY diagnostic. Rattle owns all MMIO. No network traffic.
    bl board_init
    movw r4, #65535
1:  bl timer_busy
    cbz r0, 2f
    subs r4, #1
    bne 1b
    b fault
2:  bl timer_start
    bl enet_prepare
    ldr r4, =200000
3:  bl enet_locked
    cbnz r0, 4f
    subs r4, #1
    bne 3b
    b failed
4:  bl enet_route
    movs r0, #20
    bl delay_ticks
    bl phy_release
    movs r0, #20
    bl delay_ticks
    ldr r0, =0x600a0000       @ Clause 22 PHY 0, register 2
    bl transaction
    mov r6, r0
    ldr r0, =0x600e0000       @ register 3
    bl transaction
    mov r1, r0
    mov r0, r6
    bl phy_id
    cmp r0, #1
    bne failed
    ldr r0, =0x505e0081       @ RCSR, RMII 50 MHz clock input
    bl transaction
link_loop:
    ldr r0, =0x60060000       @ read BMSR twice to clear latch-low
    bl transaction
    ldr r0, =0x60060000
    bl transaction
    bl phy_link
    bl led
    movs r0, #100
    bl delay_ticks
    b link_loop
failed:
    movs r0, #1
    bl led
    movs r0, #125
    bl delay_ticks
    movs r0, #0
    bl led
    movs r0, #125
    bl delay_ticks
    b failed
.thumb_func
transaction:
    mov r10, lr
    bl mdio_start
    movw r4, #65535
5:  bl mdio_complete
    cbnz r0, 6f
    subs r4, #1
    bne 5b
    b failed
6:  bl mdio_data
    bx r10
.thumb_func
delay_ticks:
    mov r10, lr
    mov r5, r0
    bl now_ms
    mov r4, r0
    ldr r11, =4000000
7:  bl now_ms
    subs r0, r0, r4
    cmp r0, r5
    bhs 8f
    subs r11, #1
    bne 7b
    b fault
8:  bx r10
