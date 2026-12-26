#include <Arduino.h>
#if !defined(ARDUINO_TEENSY41) || LED_BUILTIN != 13
#error "Use the Teensy 4.1 board and its built-in LED"
#endif
#ifdef RATTLE
#include "generated.h"
#else
#include "reference.h"
#endif

static uint32_t last_ms;
static bool level;

void setup() {
    pinMode(LED_BUILTIN, OUTPUT);
    digitalWriteFast(LED_BUILTIN, LOW);
    last_ms = millis();
}

void loop() {
    const uint32_t now = millis();
    const bool next = blink(now - last_ms, level);
    if (next != level) {
        last_ms = now;
        level = next;
        digitalWriteFast(LED_BUILTIN, level);
    }
}
