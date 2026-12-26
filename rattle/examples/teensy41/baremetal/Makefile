# SPDX-License-Identifier: Apache-2.0
.DELETE_ON_ERROR:
CROSS ?= arm-none-eabi-
SDK ?= $(abspath ../.sdk)
RATTLE_HOME ?= $(SDK)/rattle
LIB := $(RATTLE_HOME)/lib
RT := $(RATTLE_HOME)/bin/rattle
.PHONY: all clean test
all: out/blink.hex
out:
	mkdir -p $@
out/blink.rtm: ../src/lib.rt $(RT) $(LIB)/core.rti $(LIB)/core.rtc | out
	$(RT) mir --crate-name blink --library-crates core --interface $(LIB)/core.rti --codegen-interface $(LIB)/core.rtc --output $@ $<
out/blink.s: out/blink.rtm thumb.py ../lower.py
	python3 thumb.py $< $@
out/blink.o: out/blink.s
	$(CROSS)as -mcpu=cortex-m7 -mthumb -o $@ $<
out/board.o: board.s | out
	$(CROSS)as -mcpu=cortex-m7 -mthumb -o $@ $<
out/blink.elf: out/board.o out/blink.o flash.ld
	$(CROSS)ld -T flash.ld -Map=out/blink.map -o $@ out/board.o out/blink.o
out/blink.hex: out/blink.elf
	$(CROSS)objcopy -O ihex $< $@
test: all
	python3 test.py
clean:
	rm -rf out

.PHONY: negative
negative: all
	python3 negative.py "$(RATTLE_HOME)" "$(CROSS)"
