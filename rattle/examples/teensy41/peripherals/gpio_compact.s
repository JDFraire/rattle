@ SPDX-License-Identifier: Apache-2.0
@ Test-only size alternative for the toggle on GPIO7_IO03.
.syntax unified
.thumb
.section .text.small,"ax"
.global small
.thumb_func
small:
ldr r0, =0x4200408c
movs r1,#8
str r1,[r0]
dsb
bx lr
.ltorg
