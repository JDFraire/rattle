# Seguimiento de Rattle en Teensy 4.1

[Auditoría de periféricos](PERIFERICOS.md) · [Criterios de cierre y ficha reutilizable](CRITERIOS.md) · [Compilación y pruebas](peripherals/README.md)

**Prioridad actual** — Completar la capa de hardware (HAL) antes del RTOS. Los contratos se escriben junto con cada función. La meta es compilar aplicaciones desde Rattle sin Teensyduino y separar el código de la placa, el i.MX RT1062 y el Cortex-M7.

**Línea base del 26 de diciembre de 2026** — Revisión [9fc02c6](https://github.com/JDFraire/rattle/commit/9fc02c6a6f06c916a37964025a9eb058edc0c5bd). Hay cinco imágenes de diagnóstico. Ningún controlador ha completado los doce criterios de cierre. Todas las pruebas físicas figuran pendientes en la [matriz generada](results/coverage.csv).

**Avance de GPIO** — [Ficha IO01 e IO02A](peripherals/GPIO.md). Tres imágenes adicionales para interrupciones, [gestor compartido](peripherals/GPIO_COMPARTIDO.md), siete modos de pin y cinco disparadores en 55 rutas normales y 55 rápidas. Las cifras de la línea base corresponden a la revisión anterior.

**Propiedad de recursos** — [Interfaz y límites de la demostración](peripherals/RECURSOS.md). GPIO, UART, I²S y Ethernet usan el mismo gestor en sus diagnósticos. SPI e I²C ya tienen perfiles de reserva.

## Qué hacer primero

| ID | Pendiente | Evidencia que permite avanzar |
|---|---|---|
| T01 | Repetir el arranque con alimentación en frío y medir Blink en el pin 13 | Captura de 60 s, frecuencia, ciclo útil y dispersión con [capture.py](capture.py). Comparar con el control C++ |
| T02 | Probar LPUART6 con un adaptador de 3.3 V | Registro de eco a 115200 8N1, inactividad, error y recuperación |
| T03 | Validar I²S en SAI1 con el puente digital 7–8, sin códec | Capturas de MCLK, BCLK, LRCLK y datos para 44.1 y 48 kHz. Verificar canales, continuidad y errores de DMA |
| T04 | Probar ENET1 en la placa con PHY y conector de red | Identificación del PHY, enlace y reconexión. Comprobar por separado RX/TX con tramas reales y propiedad de buffers |
| T05 | Completar las transacciones SPI e I²C y la adquisición ADC | Dispositivo de referencia, transferencia correcta, fallo inducido y reinicio sin perder otros recursos |
| T06 | Completar el arbitraje en los demás drivers y medir secciones críticas | Conflicto de pin o DMA rechazado, prioridades de IRQ, tiempo máximo de espera y liberación verificables |
| T07 | Ejercitar [eDMA y DMAMUX](peripherals/DMA.md) en placa | Confirmar copia íntegra, desconexión, cancelación selectiva, dos canales por IRQ y latencia bajo carga |
| T08 | Validar [temporizadores](peripherals/TIMERS.md) en placa con analizador y DWT | Periodo, jitter, captura, PWM, latencia de los siete vectores y disparo único bajo carga |
| T09 | Validar [FlexPWM y XBAR](peripherals/FLEXPWM_XBAR.md) sin etapa de potencia | Medir PWM simple y complementario, tiempo muerto, apagado por falla, disparos de ADC_ETC y transferencias temporizadas |

Estas pruebas son independientes. Consultar las [instrucciones de cableado](peripherals/README.md) antes de cargar cada HEX. Retirar el puente I²S al cambiar de prueba. Una carga reemplaza la aplicación instalada.

## Hitos propuestos

Los números de versión sirven para organizar el trabajo. Las casillas marcadas registran resultados concretos, incluso si el hito completo sigue abierto.

### v0.1 · Compilación y arranque independientes

- [x] B01. Comparar Blink no bloqueante en C++ y Rattle con puente C++. Las [imágenes de control](results/test.json) coinciden byte por byte.
- [x] B02. Ejecutar Blink con [arranque propio](baremetal/README.md) y emisión Thumb-2 para un subconjunto de MIR.
- [x] B03. Generar acceso a registros desde datos NXP fijados por versión y comprobar los anchos de transferencia en emulación.
- [ ] B04. Ampliar el backend con enteros de 8 a 64 bits, aritmética, ciclos, tipos compuestos, préstamos, llamadas entre módulos y asignación de registros. Probar AAPCS32, pila y casos límite.
- [ ] B05. Integrar el backend al compilador, producir ELF directamente y regenerar el catálogo de forma separada. Repetir la compilación sin Python como traductor ni SDK externo en la ruta de aplicación.
- [ ] B06. Implementar el runtime mínimo. Inicializar .data y .bss, vectores, excepciones y relojes. Migrar el arranque a Rattle y auditar el ensamblador residual. Validar el perfil de 600 MHz por separado.
- [ ] B07. Cubrir MMIO volátil, barreras, atómicos, FPU y DSP. Contrastar el código generado con pruebas de instrucciones y llamadas.

### v0.2 · Drivers nativos por instancia

- [x] H01. Inventariar los 117 bloques del SVD y ejercitar los accesos en memoria emulada. La relación entre instancias y pines se detalla en la [auditoría](PERIFERICOS.md).
- [x] H02. Generar cinco HEX para Blink, UART, enlace Ethernet e I²S a dos frecuencias. Véanse los [resultados generales](results/peripherals.json) y de [audio](results/audio.json).
- [ ] H03. Completar cada fila de la auditoría con su API, contratos, inicialización, operación, errores y cierre. Separar las instancias con avances diferentes.
- [ ] H04. Documentar recursos dedicados, funciones internas, pines compartidos, variantes de placa y accesorios. Justificar cualquier exclusión con referencia al esquema o manual.
- [ ] H05. Verificar convivencia entre I²S, Ethernet y SDIO bajo carga. Medir pérdidas, latencia, uso de RAM, conflictos de DMA, reloj y caché.
- [x] G01. Probar apertura, operación, errores, interrupciones y cierre de GPIO en [emulación](results/gpio.json). Contrastar las rutas y el [costo del toggle](results/gpio_compare.json) con Teensyduino.
- [x] G02. Arbitrar en una imagen las IRQ combinadas, los relojes y el acceso exclusivo a cada pin. [110 rutas emuladas](results/gpio_shared.json), con claves caducadas, prioridades y cierres intercalados.
- [ ] G02A. Validar ambos bancos, modos eléctricos y latencia en la placa según la [ficha GPIO](peripherals/GPIO.md).
- [x] G03. Reducir instrucciones de lectura, escritura e inversión en GPIO7 y comparar con C++ a tres niveles de optimización. [Resultados en emulación](results/gpio_compare.json).
- [ ] G04. Comparar en placa ciclos, dispersión y consumo de las variantes directa y compacta. Medir el ciclo completo de reserva y cierre, preempción y duración de PRIMASK.
- [x] G05. Comparar en emulación el cuerpo de la IRQ 157 con un [control C++ equivalente](results/gpio_irq_compare.json) para siete cargas. Conservar las ventajas mediante pruebas de regresión.

- [x] D01. [Motor eDMA](peripherals/DMA.md) con 32 canales, fuentes exclusivas, 16 vectores de finalización y siete rutas. Ver [pruebas](results/dma.json).
- [x] D02. [Contratos de posesión](peripherals/dma_model.rt), rechazo de ocho mutaciones y [comparación de cuatro decisiones contra C++](results/dma_compare.json).
- [x] D03. Integrar SAI1 con RX de un bloque, TX circular y devolución antes de la lectura por la CPU. Probar errores tardíos y ajenos en ambas tasas.
- [x] D04. [Doble buffer, coherencia de caché y scatter/gather](results/dma_stream.json) en emulación. Verificar error compartido, enlace mayor, PIT 0–3 y retrasos de la CPU.
- [x] D05A. Probar solicitudes de ADC1, LPUART6 y LPSPI4, arranque con caché, dos tasas de audio y [ciclo de reserva a cierre](results/dma_cycle.json) con control C++.
- [x] D05B. Comprobar equivalencia MIR–Thumb de las diez políticas puras en las imágenes que las enlazan. Ver [alcance y límites](peripherals/DMA.md).
- [ ] D05C. T07 en placa. Medir coherencia con caché activa, errores y latencia de IRQ, PIT, caudal, jitter y margen de reposición. Validar ADC, UART y SPI con dispositivos reales.
- [ ] D06. Extender la prueba al adaptador MMIO y la intercalación de peticiones de bus e interrupciones. Las pruebas actuales inyectan carreras concretas.

- [x] TM01. [PIT, GPT y QuadTimer](peripherals/TIMERS.md) con reserva por contador, 49 perfiles, siete vectores y recuperación de fallos. [Evidencia emulada](results/timers.json).
- [x] TM02. Demostrar seis políticas y cinco transiciones de estado, rechazar seis mutaciones y comprobar la equivalencia MIR–Thumb de las decisiones puras. [Control C++](results/timer_compare.json).
- [ ] TM03. Probar la correspondencia del adaptador MMIO con el modelo y la composición con GPIO y DMA. Extender la captura DMA de TMR, el encadenamiento PIT y los divisores.
- [ ] TM04. Ejecutar T08 y comparar en placa con Teensyduino. Mantener abierto el cierre de IO09, IO13 e IO14 hasta completar los doce criterios.

- [x] PX01. Integrar [FlexPWM y XBAR](peripherals/FLEXPWM_XBAR.md) con reserva por submódulo y destino. [Tres imágenes emuladas](results/wave_report.json), 22 vectores y cuatro canales con solicitudes de XBARA1.
- [x] PX02. Verificar siete políticas, siete operaciones del modelo, nueve mutaciones y equivalencia de políticas enlazadas. [Comparación de las variantes rápida y compacta](results/wave_compare.json).
- [ ] PX03. Extender la prueba al adaptador y a las carreras de recarga, falla y DMA. Completar captura, modulación por DMA, sincronización entre submódulos, rutas XBAR por pin y composición con AOI y ADC_ETC.
- [ ] PX04. Ejecutar T09, medir caché, jitter y consumo, comparar con Teensyduino y determinar el costo real de ambas variantes.

### v0.3 · Garantías de hardware y concurrencia

- [x] V01. Comprobar contratos de [Blink](src/lib.rt), [políticas compartidas](peripherals/policy.rt) y [audio](peripherals/audio_policy.rt). Incluir mutaciones que deben fallar.
- [x] R01. Compartir reservas, claves y compuertas entre GPIO y perfiles de periféricos. [Pruebas cruzadas](results/resources.json) con pines, canales DMA, raíces de reloj y vectores.
- [x] R02. Demostrar la reserva y devolución en [tablas arbitrarias](peripherals/resource_model.rt), la terminación del recorrido, la exclusión entre dos clientes y las transiciones de IRQ y compuertas.
- [ ] R03. Probar que las listas emitidas cubren todos los conflictos y que el puente Thumb implementa el modelo. Cubrir fallos asíncronos, eventos y barreras.
- [ ] R04. Completar perfiles por instancia, validación física de la cancelación DMA, entrega de IRQ de otros bloques y comprobación del apagado antes de liberar. Comparar el costo de reserva y cierre.
- [ ] V02. Especificar estados del periférico, dueño de cada recurso, precondiciones, efectos, cancelación y salida ante fallos. Documentar las hipótesis sobre hardware y código unsafe.
- [ ] V03. Modelar registros con efectos al leer o escribir, cambios asíncronos y transferencias CPU–DMA. Probar exclusión, coherencia, límites y seguridad ante interrupciones.
- [ ] V04. Modelar las instrucciones Thumb usadas y demostrar que el código generado preserva la semántica del MIR. Registrar la frontera de confianza por firmware.
- [ ] V05. Analizar cotas de pila y tiempos de ejecución en el peor caso, incluidos cachés, arbitraje de memoria, DMA e interrupciones. Separar las cotas demostradas de los máximos observados.

### v0.4 · Validación y rendimiento

- [ ] M01. Ejecutar T01–T06, ampliar las pruebas a todas las instancias aplicables y completar una [ficha de cierre](CRITERIOS.md) por instancia y modo.
- [ ] M02. Comparar con Teensyduino y C/C++ bare metal. Añadir Rust embebido y FreeRTOS cuando haya una carga equivalente. Medir flash, RAM, pila máxima, ciclos, latencia, jitter, consumo, compilación y tiempo de prueba formal.
- [ ] M03. Exigir [paridad como mínimo](CRITERIOS.md#rendimiento-exigido-para-el-cierre) frente a Teensyduino o al control equivalente. Superar los empates o documentar el límite por métrica. Conservar contratos y pruebas de regresión.
- [ ] M04. Automatizar regresiones en banco, compilaciones reproducibles, captura de fallos y trazabilidad de cada imagen con su revisión, configuración y hash.

| Referencia de Blink | Flash | Qué se comparó |
|---|---:|---|
| [Teensyduino y USB Serial](results/test.json) | 21 504 B | C++ y Rattle con puente |
| [Teensyduino sin USB](results/no-usb.json) | 16 384 B | Control adaptado con dos ajustes |
| [Arranque independiente](results/baremetal.json) | 6 080 B | GPIO y GPT en ensamblador |
| [HAL en Rattle](results/peripherals.json) | 7 072 B | Accesos generados y llamadas a drivers |

Los servicios y el arranque varían. Estos tamaños no permiten concluir que un lenguaje sea más rápido. Conservar los [tiempos de compilación originales](results/bench.json) y registrar nuevas series por separado.

### v0.5 · Primer RTOS, después de la HAL

- [ ] K01. Revisar los cierres de la HAL aplicable a la placa. Resolver bloqueos de temporización, memoria e interrupciones antes de integrar el kernel.
- [ ] K02. Arrancar dos tareas con pila estática, prioridades distintas, SysTick y cambio de contexto PendSV. Comprobar la selección de tarea y la preservación del contexto.
- [ ] K03. Evolucionar del planificador cooperativo al preventivo. Añadir canales, exclusión mutua, herencia de prioridad, detección de interbloqueos y aislamiento MPU.
- [ ] K04. Analizar plazos y presupuestos de CPU y memoria. Probar recuperación, bajo consumo y trazabilidad de fallos con cargas reproducibles.

### Herramientas y portabilidad

- [ ] X01. Preparar CLI, gestión de dependencias, simulación, depuración, perfilado, informes de garantías e integración con VS Code.
- [ ] X02. Diseñar carga USB y actualización por Ethernet con autenticación, recuperación de imagen e interrupción de energía en banco.
- [ ] X03. Separar HAL, arquitectura, chip y placa. Probar primero otro Cortex-M7 y evaluar M4, M33 y RISC-V con los mismos contratos públicos.

## Cómo actualizar el seguimiento

1. Elegir un ID y delimitar instancia, modo y placa. Copiar la ficha de [criterios](CRITERIOS.md) cuando empiece el trabajo.
2. En la misma revisión que el cambio, enlazar la ficha desde la auditoría y anotar estado, siguiente prueba y bloqueos. Mantener abiertas las casillas sin evidencia.
3. Regenerar las pruebas según la [guía](peripherals/README.md). La tabla de registros se genera en `out/coverage.csv` y se compara con `results/coverage.csv`. Registrar decisiones y mediciones físicas en las fichas.
4. Marcar un hito como terminado solo cuando todas sus tareas aplicables estén resueltas. Reabrir el criterio afectado si cambia un contrato, reloj, ruta, compilador o supuesto de hardware que invalide su evidencia.
