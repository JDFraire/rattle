/* SPDX-License-Identifier: Apache-2.0 */
ENTRY(reset)
MEMORY {
    FLASH (rx) : ORIGIN = 0x60000000, LENGTH = 7936K
    /* Dedicated stack inside fixed OCRAM, independent of FlexRAM banking. */
    STACK (rw) : ORIGIN = 0x2027fc00, LENGTH = 1024
}
PHDRS { flash PT_LOAD FLAGS(5); ram PT_LOAD FLAGS(6); }
SECTIONS {
    .image : {
        KEEP(*(.fcb))
        . = 0x1000;
        KEEP(*(.ivt))
        . = 0x1400;
        KEEP(*(.vectors))
        *(.text*)
        *(.rodata*)
        . = ALIGN(16);
    } > FLASH :flash
    .stack (NOLOAD) : {
        . += LENGTH(STACK);
        stack_top = .;
    } > STACK :ram
    .mutable : { *(.data* .bss* COMMON) } > STACK :ram
    image_size = SIZEOF(.image);
    ASSERT(SIZEOF(.mutable) == 0, "startup does not initialize mutable data")
    ASSERT(ivt == 0x60001000 && vectors == 0x60001400, "invalid boot layout")
}
