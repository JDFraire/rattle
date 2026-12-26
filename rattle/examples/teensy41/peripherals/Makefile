# SPDX-License-Identifier: Apache-2.0
.DELETE_ON_ERROR:
CROSS ?= arm-none-eabi-
RATTLE_HOME ?= $(abspath ../.sdk/rattle)
export RATTLE_HOME CROSS
RT := $(RATTLE_HOME)/bin/rattle
LIB := $(RATTLE_HOME)/lib
ASFLAGS := -mcpu=cortex-m7 -mthumb
CORE := ../baremetal
GEN := pac.py native.py gpio_lower.py catalog.py bus.rt policy.rt ../lower.py $(RT) $(LIB)/core.rti $(LIB)/core.rtc
.PHONY: all index test clean
all: out/timers.hex out/dma_cached.hex out/dma.hex out/gpio_shared.hex out/gpio.hex out/gpio_fast.hex out/i2s44100.hex out/i2s48000.hex out/stream44100.hex out/stream48000.hex out/blink.hex out/uart.hex out/enet.hex out/frames.o out/channels.o
out:
	mkdir -p out
index: out/index
out/index: catalog.py | out
	python3 catalog.py
	touch $@
out/blink_io.o: blink_io.rt $(GEN) | out/index
	python3 pac.py driver blink_io.rt --pin 13 --name blink_io
out/uart.o: uart.rt $(GEN) | out/index
	python3 pac.py driver uart.rt --route 0:LPUART6_RX --route 1:LPUART6_TX --name uart
out/board.o: $(CORE)/board.s poll.s | out
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_IO=1 -o $@ $<
out/blink.o: ../src/lib.rt $(CORE)/thumb.py $(GEN) | out
	$(RT) mir --crate-name blink --library-crates core --interface $(LIB)/core.rti --codegen-interface $(LIB)/core.rtc --output out/blink.rtm $<
	python3 $(CORE)/thumb.py out/blink.rtm out/blink.s
	$(CROSS)as $(ASFLAGS) -o $@ out/blink.s
out/blink.elf: out/board.o out/blink.o out/blink_io.o $(CORE)/flash.ld
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/blink.map -o $@ $(filter %.o,$^)
out/uart_boot.o: $(CORE)/board.s | out
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_UART=1 -o $@ $<
out/uart.elf: out/uart_boot.o out/uart.o out/uart_manager.o $(CORE)/flash.ld
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/uart.map -o $@ $(filter %.o,$^)
out/%.hex: out/%.elf
	$(CROSS)objcopy -O ihex $< $@
test: all index out/gpio_all.elf
	python3 timer_test.py
	python3 pac.py all
	python3 test.py
	python3 audio_test.py
	python3 dma_test.py
	python3 dma_stream_test.py
	python3 gpio_test.py
	python3 gpio_shared_test.py
	python3 resources_test.py
clean:
	rm -rf out

out/enet.o: enet.rt blink_io.rt $(GEN) | out/index
	cat blink_io.rt enet.rt > out/link.rt
	python3 pac.py driver out/link.rt --pin 13 --name enet
out/enet_boot.o: enet.s $(CORE)/board.s | out
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_ENET=1 -o $@ $(CORE)/board.s
out/enet.elf: out/enet_boot.o out/enet.o out/enet_manager.o $(CORE)/flash.ld
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/enet.map -o $@ $(filter %.o,$^)

.PHONY: prove
export LOGIC_SRC ?= $(abspath ../.sdk/upstream)
export CHECKED ?= $(abspath ../.sdk/proofs)
prove: wave-prove
	python3 timer_proof.py
	python3 contracts.py

out/frames.o: frames.rt $(GEN) | out/index
	python3 pac.py driver frames.rt --name frames

out/channels.o: channels.py $(GEN) | out/index
	python3 channels.py

.PHONY: verify
verify: prove test
	$(MAKE) -C .. prove
	cmp out/coverage.csv ../results/coverage.csv
	cmp out/test.json ../results/peripherals.json
	cmp out/audio.json ../results/audio.json
	cmp out/dma.json ../results/dma.json
	cmp out/dma_stream.json ../results/dma_stream.json
	cmp out/gpio.json ../results/gpio.json
	cmp out/gpio_shared.json ../results/gpio_shared.json
	cmp out/resources.json ../results/resources.json
	cmp out/timers.json ../results/timers.json

out/i2s.o: audio_policy.rt i2s.rt $(GEN) | out/index
	cat audio_policy.rt i2s.rt > out/audio.rt
	python3 pac.py driver out/audio.rt --name i2s --pin 13 --route 7:SAI1_TX_DATA00 --route 8:SAI1_RX_DATA00 --route 20:SAI1_RX_SYNC --route 21:SAI1_RX_BCLK --route 23:SAI1_MCLK
out/i2s%.elf: i2s.s out/i2s.o out/i2s_manager.o $(CORE)/board.s $(CORE)/flash.ld
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_I2S=1 --defsym RATE=$* -o out/i2s$*_boot.o $(CORE)/board.s
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/i2s$*.map -o $@ out/i2s$*_boot.o out/i2s.o out/i2s_manager.o
out/stream%.elf: i2s.s out/i2s.o out/i2s_manager.o $(CORE)/board.s $(CORE)/flash.ld
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_I2S=1 --defsym STREAM=1 --defsym RATE=$* -o out/stream$*_boot.o $(CORE)/board.s
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/stream$*.map -o $@ out/stream$*_boot.o out/i2s.o out/i2s_manager.o
.PRECIOUS: out/i2s%.elf out/stream%.elf

GPIO_GEN := gpio_irq.rt gpio_pin.rt.in gpio_policy.rt $(GEN)
out/gpio.o: $(GPIO_GEN) | out/index
	python3 pac.py driver gpio_irq.rt --name gpio --gpio 2 --gpio 13
out/gpio_fast.o: $(GPIO_GEN) | out/index
	python3 pac.py driver gpio_irq.rt --name gpio_fast --fast-gpio 2 --fast-gpio 13
out/gpio.elf: IRQ := 86
out/gpio_fast.elf: IRQ := 157
out/gpio.elf out/gpio_fast.elf: out/%.elf: out/%.o gpio_irq.s $(CORE)/board.s $(CORE)/flash.ld
	$(CROSS)as $(ASFLAGS) --defsym GPIO_IRQ=$(IRQ) -o out/$*_boot.o $(CORE)/board.s
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/$*.map -o $@ out/$*_boot.o $<

.PHONY: gpio-test
gpio-test: out/gpio.hex out/gpio_fast.hex
	python3 gpio_test.py

# Optional reference. The firmware and its tests never link against this object.
SDK ?= $(abspath ../.sdk)
.PHONY: gpio-compare
gpio-compare: out/gpio_fast.o
	$(CROSS)as $(ASFLAGS) -o out/gpio_compact.o gpio_compact.s
	for opt in O2 O3 Os; do \
		$(SDK)/tools/arm/bin/arm-none-eabi-g++ -$$opt -ffunction-sections -mcpu=cortex-m7 -mthumb -mfpu=fpv5-d16 -mfloat-abi=hard -std=gnu++17 -fno-exceptions -fno-rtti -D__IMXRT1062__ -DARDUINO_TEENSY41 -DTEENSYDUINO=162 -DARDUINO=10819 -DF_CPU=600000000 -DUSB_SERIAL -DLAYOUT_US_ENGLISH -I$(SDK)/avr/cores/teensy4 -c gpio_control.cpp -o out/gpio_control_$$opt.o || exit 1; \
	done
	python3 gpio_compare.py $(SDK)/avr/cores/teensy4/core_pins.h

RESOURCES := resources.py resources.s resource.rt $(GEN)
out/uart_manager.o out/i2s_manager.o out/enet_manager.o out/dma_manager.o: out/%_manager.o: $(RESOURCES) | out/index
	python3 resources.py $*

SHARED_GEN := $(RESOURCES) gpio_shared.py gpio_api.rt gpio_owner.rt gpio_demo.rt gpio_manager.s $(GPIO_GEN) $(CORE)/flash.ld $(CORE)/board.s
out/gpio_shared.elf: $(SHARED_GEN) | out/index
	python3 gpio_shared.py
out/gpio_all.elf: $(SHARED_GEN) | out/index
	python3 gpio_shared.py --exhaustive
.PHONY: gpio-shared-test
gpio-shared-test: out/gpio_shared.hex out/gpio_all.elf
	python3 gpio_shared_test.py

.PHONY: gpio-irq-compare
gpio-irq-compare: out/gpio_all.elf
	for opt in O2 O3 Os; do \
		$(SDK)/tools/arm/bin/arm-none-eabi-g++ -$$opt -mcpu=cortex-m7 -mthumb -fno-exceptions -fno-rtti -c gpio_irq_control.cpp -o out/irq_$$opt.o || exit 1; \
	done
	python3 gpio_irq_compare.py

out/i2s_manager.o out/dma_manager.o: dma.py dma.s dma_stream.s dma_lower.py dma_policy.rt dma_client.rt gpio_api.rt
out/dma_manager.o: dma_irq.s dma_extra.s gpio_owner.rt
out/dma_boot.o: $(CORE)/board.s dma_demo.s | out
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_DMA=1 -o $@ $<
out/dma_cached_boot.o: $(CORE)/board.s dma_demo.s dma_cache_boot.s | out
	$(CROSS)as $(ASFLAGS) --defsym RATTLE_DMA=1 --defsym DMA_CACHE=1 -o $@ $<
out/dma_cached.elf: out/dma_cached_boot.o out/dma_manager.o $(CORE)/flash.ld
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/dma_cached.map -o $@ $(filter %.o,$^)
out/dma.elf: out/dma_boot.o out/dma_manager.o $(CORE)/flash.ld
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/dma.map -o $@ $(filter %.o,$^)
.PHONY: dma-test
dma-test: out/dma_cached.hex out/dma.hex out/i2s44100.hex out/i2s48000.hex out/stream44100.hex out/stream48000.hex
	python3 dma_test.py
	python3 dma_stream_test.py
	python3 audio_test.py

.PHONY: dma-compare
dma-compare: out/dma.hex
	for opt in O2 O3 Os; do \
		$(SDK)/tools/arm/bin/arm-none-eabi-g++ -$$opt -mcpu=cortex-m7 -mthumb -fno-exceptions -fno-rtti -c dma_control.cpp -o out/d_$$opt.o || exit 1; \
	done
	python3 dma_compare.py
	for opt in O2 O3 Os; do \
		$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -o out/control_$$opt.elf out/dma_boot.o out/dma_plan.o out/dma_resource.o out/d_$$opt.o out/dma_shared_irq.o out/dma_dma_client.o || exit 1; \
		$(CROSS)objcopy -O ihex out/control_$$opt.elf out/control_$$opt.hex || exit 1; \
	done
	python3 dma_cycle.py

.PHONY: dma-equivalence
dma-equivalence: out/dma_cached.elf out/dma.elf out/i2s44100.elf out/i2s48000.elf out/stream44100.elf out/stream48000.elf
	python3 dma_equivalence.py

.PHONY: timer-prove
timer-prove: wave-prove
	python3 timer_proof.py

TIMER_GEN := timer_lower.py timers.py timers.s timer_policy.rt timer_client.rt gpio_owner.rt gpio_api.rt dma_lower.py $(RESOURCES) $(CORE)/board.s $(CORE)/flash.ld
out/timers.elf: $(TIMER_GEN) | out/index
	python3 timers.py
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/timers.map -o $@ out/timer_board.o out/timer.o out/timer_policy.o out/timer_share.o out/timer_resource.o out/timer_client.o
.PHONY: timer-test
timer-test: out/timers.hex
	python3 timer_test.py

.PHONY: timer-equivalence timer-compare
timer-equivalence: out/timers.elf
	python3 timer_equivalence.py
timer-compare: out/timers.hex
	for opt in O2 O3 Os; do \
		$(SDK)/tools/arm/bin/arm-none-eabi-g++ -$$opt -mcpu=cortex-m7 -mthumb -fno-exceptions -fno-rtti -c timer_control.cpp -o out/timer_$$opt.o || exit 1; \
		$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -o out/timer_$$opt.elf out/timer_board.o out/timer.o out/timer_$$opt.o out/timer_share.o out/timer_resource.o out/timer_client.o || exit 1; \
		$(CROSS)objcopy -O ihex out/timer_$$opt.elf out/timer_$$opt.hex || exit 1; \
	done
	python3 timer_compare.py

.PHONY: wave-prove
wave-prove:
	python3 wave_proof.py

# Freestanding ARM C used only at the MMIO boundary. No runtime libraries.
WAVE_CC ?= $(if $(wildcard $(SDK)/tools/arm/bin/arm-none-eabi-gcc),$(SDK)/tools/arm/bin/arm-none-eabi-gcc,$(CROSS)gcc)
WAVE_COMMON = out/wave_dma_policy.o out/wave_board.o out/wave_resource.o out/wave_client.o
WAVE_GEN = dma.py dma.s dma_stream.s dma_policy.rt wave_gen.py wave_policy.rt wave_client.rt wave_lower.py timer_lower.py dma_lower.py gpio_api.rt $(RESOURCES) $(CORE)/board.s
out/wave.stamp: $(WAVE_GEN) | out/index
	python3 wave_gen.py
	touch $@
out/wave.elf out/wave_all.elf: out/%.elf: out/wave.stamp wave.c $(CORE)/flash.ld
	$(WAVE_CC) -std=c11 -Wall -Wextra -Werror -Os -ffreestanding -fno-builtin -mcpu=cortex-m7 -mthumb -DWAVE_TABLE='"out/$*.h"' -c wave.c -o out/$*_io.o
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -Map=out/$*.map -o $@ $(WAVE_COMMON) out/$*_manager.o out/$*_io.o out/wave_policy.o
.PHONY: wave-test
wave-test: out/wave.hex out/wave_all.hex out/wave_small.hex
	python3 wave_test.py

.PHONY: wave-compare wave-equivalence wave-verify
wave-equivalence: out/wave.elf out/wave_all.elf out/wave_small.elf
	python3 wave_equivalence.py
wave-compare: out/wave.hex out/wave_all.hex out/wave_small.hex
	for opt in O2 O3 Os; do \
		$(SDK)/tools/arm/bin/arm-none-eabi-g++ -$$opt -mcpu=cortex-m7 -mthumb -fno-exceptions -fno-rtti -c wave_control.cpp -o out/wave_$$opt.o || exit 1; \
		$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -o out/wave_$$opt.elf $(WAVE_COMMON) out/wave_manager.o out/wave_io.o out/wave_$$opt.o || exit 1; \
		$(CROSS)objcopy -O ihex out/wave_$$opt.elf out/wave_$$opt.hex || exit 1; \
	done
	python3 wave_compare.py $(SDK)/avr/cores/teensy4/pwm.c

wave-verify: wave-test wave-prove wave-equivalence wave-compare
	cmp out/wave_report.json ../results/wave_report.json
	cmp out/wave_compare.json ../results/wave_compare.json

out/wave_small.elf: out/wave.elf
	$(CROSS)ld --gc-sections -T $(CORE)/flash.ld -o $@ $(WAVE_COMMON) out/wave_manager.o out/wave_io.o out/wave_small.o


# Preserve the binutils-only build of the earlier probes.
ifneq ($(shell command -v $(WAVE_CC) 2>/dev/null),)
all: out/wave.hex
test: wave-test
endif
