# PJRC Linux archives extracted under SDK; override CORE and CROSS for an IDE install.
SDK ?= $(CURDIR)/.sdk
RATTLE_HOME ?= $(SDK)/rattle
LOGIC_SRC ?= $(SDK)/upstream
CHECKED ?= $(SDK)/proofs
export SDK RATTLE_HOME LOGIC_SRC CHECKED
SHELL := /bin/bash
.DELETE_ON_ERROR:
CORE ?= $(SDK)/avr/cores/teensy4
CROSS ?= $(SDK)/tools/arm/bin/arm-none-eabi-
RT ?= $(RATTLE_HOME)/bin/rattle
LIB ?= $(RATTLE_HOME)/lib
CPU := -mthumb -mcpu=cortex-m7 -mfloat-abi=hard -mfpu=fpv5-d16
DEFS := -D__IMXRT1062__ -DTEENSYDUINO=160 -DARDUINO=10819 -DARDUINO_TEENSY41 -DF_CPU=600000000 -DUSB_SERIAL -DLAYOUT_US_ENGLISH
FLAGS := -O2 $(CPU) $(DEFS) -Wall -g -MMD -ffunction-sections -fdata-sections -nostdlib -I$(CORE) -Iout
CPP := -std=gnu++17 -fno-exceptions -fpermissive -fno-rtti -fno-threadsafe-statics -felide-constructors -Wno-error=narrowing -Wno-psabi -Wno-maybe-uninitialized
LD := $(CORE)/imxrt1062_t41.ld
SOURCES := $(sort $(wildcard $(CORE)/*.c $(CORE)/*.cpp $(CORE)/*.S))
OBJECTS := $(addprefix out/core/,$(addsuffix .o,$(notdir $(SOURCES))))
MIR := --library-crates core --crate-name blink --interface $(LIB)/core.rti --codegen-interface $(LIB)/core.rtc
.PHONY: all core clean test prove
all: out/cpp.hex out/rattle.hex
core: out/core.a
out/core:
	mkdir -p $@
out/core/%.c.o: $(CORE)/%.c | out/core
	$(CROSS)gcc $(FLAGS) -c $< -o $@
out/core/%.cpp.o: $(CORE)/%.cpp | out/core
	$(CROSS)g++ $(FLAGS) $(CPP) -c $< -o $@
out/core/%.S.o: $(CORE)/%.S | out/core
	$(CROSS)gcc $(FLAGS) -x assembler-with-cpp -c $< -o $@
out/core.a: $(OBJECTS)
	$(CROSS)gcc-ar rcs $@ $^
out/blink.rtm: src/lib.rt $(LIB)/core.rti $(LIB)/core.rtc $(RT) | out/core
	$(RT) mir $(MIR) --output $@ $<
out/generated.h: out/blink.rtm lower.py
	python3 lower.py $< $@
out/rattle.o: main.cpp out/generated.h
	$(CROSS)g++ $(FLAGS) $(CPP) -DRATTLE -c $< -o $@
out/cpp.o: main.cpp reference.h | out/core
	$(CROSS)g++ $(FLAGS) $(CPP) -c $< -o $@
out/%.elf: out/%.o out/core.a $(LD)
	$(CROSS)gcc -O2 $(CPU) -Wl,--gc-sections,--relax,--no-warn-rwx-segments,-Map,$@.map -T$(LD) -o $@ $< out/core.a -larm_cortexM7lfsp_math -lm -lstdc++
out/%.hex: out/%.elf
	$(CROSS)objcopy -O ihex -R .eeprom $< $@
prove:
	python3 prove.py
test: all
	python3 test.py
clean:
	rm -rf out
.PRECIOUS: out/%.elf
-include $(wildcard out/*.d out/core/*.d)

.PHONY: bench negative
bench:
	python3 bench.py
negative:
	python3 prove.py --negative
	python3 negative.py
