# Periféricos de Teensy 4.1 desde Rattle

[Seguimiento del proyecto](../PENDIENTES.md) · [Auditoría de periféricos](../PERIFERICOS.md) · [Criterios de cierre](../CRITERIOS.md)

El primer nivel da acceso a los registros descritos por NXP para el i.MX RT1062. El segundo genera funciones para habilitar relojes, seleccionar rutas y manejar GPIO. Cada aplicación incluye los recursos que pide. El tercer nivel son los drivers de protocolo. Hay firmwares de prueba para GPT1, GPIO, LPUART6, I²S y el enlace Ethernet nativo. No hay RTOS ni dependencia de Teensyduino.

| Nivel | Cobertura de esta revisión | Validación |
|---|---|---|
| Registros | 117 bloques, 6 473 registros y 12 057 funciones | Direcciones, lectura o escritura, anchos de 8, 16 y 32 bits en memoria emulada |
| Relojes | 119 nombres de compuertas CCM | Escritura que conserva otros campos, sin modelar PLL o frecuencia |
| Pines | 55 GPIO y 459 opciones digitales de multiplexado | Entrada, salida, lectura, nivel, mux, control eléctrico y selector de entrada emulados |
| [GPIO con IRQ](GPIO.md) | 55 pines con banco normal o rápido, entrada, salida y drenador abierto | 110 rutas emuladas, dos HEX con interrupción en pin 2 y LED en pin 13 |
| [Propiedad común](RECURSOS.md) | Perfiles de UART, I²S, Ethernet, SPI e I²C con arbitraje frente a GPIO | Contratos de reserva y cierre, 196 parejas de perfiles y 324 conflictos de pin |
| [Gestor de GPIO](GPIO_COMPARTIDO.md) | Claves por pin, relojes compartidos y nueve vectores | Dos entradas simultáneas en IRQ 157, conteo por propietario y comparación con C++ |
| [eDMA y DMAMUX](DMA.md) | 32 canales, siete rutas, 16 IRQ compartidas e IRQ de error | Copia, cancelación, doble buffer, D-cache, scatter/gather, enlace y PIT en emulación |
| [PIT, GPT y QuadTimer](TIMERS.md) | 22 contadores, 49 perfiles, siete vectores | Alarmas, captura, comparación y PWM en emulación con contratos y equivalencia MIR–Thumb |
| [FlexPWM y XBAR](FLEXPWM_XBAR.md) | 16 submódulos, salidas complementarias, 161 destinos y cuatro solicitudes DMA | Recarga, protección, tiempo muerto programado y rutas con disparo simulado |
| Blink | Pin 13, GPT1 a 1 kHz, cambio a los 500 ms | 20 009 consultas, 5 708 cambios con contador simulado |
| UART | LPUART6, RX 0, TX 1, 115200 8N1 nominal | Inicialización, cuatro combinaciones de estado y eco de un byte en emulación |
| I²S | SAI1, estéreo PCM16, eDMA, 44.1 y 48 kHz | Configuración y respuesta a bloques simulados |
| Ethernet nativo | ENET1, RMII, MDIO y descriptores | Pruebas de enlace simulado y de propiedad de buffers |

[Resultados medidos](../results/peripherals.json). Ninguna prueba actuó sobre una placa. El número de bloques incluye recursos internos del chip y varias instancias del mismo tipo. Algunas alternativas del silicio carecen de conexión útil en la placa. El inventario digital no representa canales analógicos ni todas las conexiones dedicadas. Los periféricos no se encienden juntos.

## Compilar y consultar

Desde esta carpeta en Linux x86-64 con AVX2, GNU Make, Bash, curl, tar, Python 3.12 y el paquete binutils-arm-none-eabi 2.40. El modo bare usa una compilación comunitaria de Rattle con hash fijado. Revisa [prepare.sh](../prepare.sh) y [catalog.py](catalog.py) antes de descargar las dependencias.

```sh
(cd .. && bash prepare.sh bare)
make -j4
python3 -m venv /tmp/rattle-t41
source /tmp/rattle-t41/bin/activate
python3 -m pip install unicorn==2.1.4 pyelftools==0.33
make test
python3 pac.py plan 0:LPUART6_RX 1:LPUART6_TX 18:LPI2C1_SDA 19:LPI2C1_SCL
```

Para incluir FlexPWM y XBAR en la compilación y las pruebas se requiere también arm-none-eabi-gcc. La [verificación completa de estos bloques](FLEXPWM_XBAR.md) se ejecuta con `make wave-verify`.

Para usar otro compilador compatible exporta RATTLE_HOME con bin/rattle y lib/core.rt{c,i}. Con `make index` se generan en `out/` los archivos `blocks.json` con bases e IRQ, `registers.json` con direcciones, anchos, acceso y campos, `clocks.json` con máscaras y `pins.csv` con las rutas digitales. Los datos de campos contienen desplazamiento, ancho, acceso y efecto de escritura cuando lo declara el SVD.

## Escribir un driver

[blink_io.rt](blink_io.rt) y [uart.rt](uart.rt) son los ejemplos completos. Para acceder a un registro utiliza su clave del catálogo con el prefijo read_ o write_. Las funciones son unsafe. Las lecturas devuelven u32 y las escrituras estrechas solo usan los 8 o 16 bits inferiores. Por ejemplo, para leer el estado de SPI4 después de configurar su reloj y modo, guarda esto en estado.rt.

```rust
pub unsafe fn spi_status() -> u32 {
    unsafe { read_lpspi4_sr() }
}
```

```sh
python3 pac.py driver estado.rt
arm-none-eabi-objdump -d out/custom.o
python3 pac.py driver uart.rt --route 0:LPUART6_RX --route 1:LPUART6_TX
```

Se generan las fuentes completas, MIR, ensamblador y objeto en `out/custom.*`. El objeto se enlaza con un arranque y un bucle que invoquen sus funciones. La opción `--pin 13` crea pin13_input, pin13_output, pin13_high, pin13_low y pin13_sample. La lectura devuelve una máscara, cero para bajo. Una ruta explícita como `--route 0:LPUART6_RX` crea route_0_lpuart6_rx(config, input_on). El primer argumento es el valor de control del pad. El segundo acepta 0 o 16 para SION. Habilita el reloj de IOMUXC antes de usarla. Las funciones enable_ seguidas por un nombre de clocks.json abren una compuerta de reloj. La fuente y los divisores se configuran aparte.

Para la API ampliada utiliza `--gpio 2` o `--fast-gpio 2`. Consulta los [modos, contratos y ejemplos GPIO](GPIO.md).

El planificador de pines rechaza asignaciones simultáneas al mismo pin, señal o selector de entrada. Por ejemplo, `python3 pac.py plan 13:GPIO2_IO03 13:LPSPI4_SCK` debe fallar. Los pines 42 a 47 comparten la tarjeta SD y 48 a 54 las huellas de memoria. Solo se admiten con `--shared` después de verificar que estén libres. La validación cubre recursos declarados en una misma invocación. El acceso directo a registros puede ignorar las reservas.

## Límites y pruebas en placa

- El generador interpreta MIR real mediante Python y emite Thumb-2 con GNU Binutils. Solo acepta un subconjunto escalar con u32, unidad, comparaciones, operaciones de bits, bifurcaciones y llamadas cortas. Hay un máximo de 254 funciones contando diez políticas y seis intrínsecos por unidad. No hay backend ARM de propósito general. [bus.rt](bus.rt) declara los intrínsecos que el emisor convierte en cargas y escrituras seguidas de DSB. No hay enlace con C.
- La emulación compara instrucciones y accesos con el catálogo y comprueba secuencias concretas. Los efectos físicos, la ROM y la temporización quedan fuera. La prueba DMA modela comandos y transferencias concretas. Los contratos de la función pura Blink no prueban el acceso a memoria, el emisor ni los drivers. El código de arranque y el bucle conservan ensamblador. Las interrupciones están enmascaradas salvo en los [diagnósticos GPIO](GPIO.md) y el [gestor compartido](GPIO_COMPARTIDO.md). Sus pruebas modelan efectos de ISR y alias de salida.
- Cada driver debe respetar bits reservados, registros de escritura única, limpieza por escritura de uno, efectos al leer, modos, arbitraje y orden de inicialización. No ejecutes una prueba exhaustiva de escrituras en hardware. El catálogo incluye fusibles, flash, alimentación y registros de sistema. Los objetos masivos solo se ejecutan sobre memoria simulada.
- Para probar, usa una placa estándar desbloqueada, de laboratorio, y guarda antes su programa. Cargar un HEX con [Teensy Loader](https://www.pjrc.com/teensy/loader.html) reemplaza la aplicación. Para reprogramar usa Program. No hay USB Serial. Empieza por `out/blink.hex` sin periféricos. Mide el pin 13 a 1 Hz y verifica un segundo arranque al reconectar.
- Para `out/uart.hex` usa un adaptador UART de lógica 3.3 V, TX del adaptador a 0, RX a 1 y tierra común. Usa alimentación por USB y deja VCC del adaptador sin conectar. Configura 115200 8N1 sin eco local. Prueba el retorno byte por byte. El ejemplo usa en exclusiva la raíz compartida de reloj UART, sin gestión de errores ni buffers. No lo combines con UARTs ya activas.

## Contratos y alcance de las comprobaciones

[policy.rt](policy.rt) define diez funciones puras con `#[total]` y poscondiciones. Se compilan como parte del código de los drivers. Cada acceso de registro usa la función transfer para aplicar el ancho correcto. Las funciones sample_ devuelven el campo en su posición original, sin desplazarlo. Por ejemplo, `sample_lpspi4_sr__rdf()` devuelve 0 o 2. Las compuertas conservan los bits ajenos a la máscara. La selección de modo restringe el argumento a sus cuatro bits bajos y el de SION al bit 4. Las políticas de Ethernet comprueban identificación, enlace, longitudes y propiedad de descriptores.

Para reproducir los contratos usa los archivos de lógica del mismo compilador. Desde esta carpeta, con el entorno de Python anterior activo, ejecuta lo siguiente.

```sh
(cd .. && bash prepare.sh bare-proof)
make verify
```

`make verify` exige theorem y typing para el módulo puro y para la función de Blink. Debe fallar la segunda poscondición de la variante que admite 1 519 bytes de recepción. Además se repite la emulación y se comparan sus resultados con la matriz guardada. La generación de firmware con make a secas omite las pruebas. El verificador trabaja sobre las funciones fuente por separado del emisor ARM. Los accesos unsafe, los datos de NXP, la secuencia de inicialización, el código máquina y los efectos físicos quedan fuera del teorema. Un registro declarado de lectura puede tener efectos al leerse. No se deben recorrer los registros en una placa.

## I²S nativo, entrada y salida

[i2s.rt](i2s.rt) configura SAI1 en modo maestro, estéreo Philips I²S, PCM16 en la mitad alta de dos ranuras de 32 bits, MSB primero, con un pulso de BCLK de adelanto para WS. RX genera los relojes y TX se sincroniza con RX. Es un diagnóstico digital con un patrón fijo. No reproduce ni graba audio. SAI2 y SAI3 tienen acceso de registro y sondeo, sin el ejemplo dúplex de SAI1.

| Señal | Pin | Dirección respecto al Teensy |
|---|---:|---|
| TX | 7 | Salida |
| RX | 8 | Entrada |
| LRCLK / WS | 20 | Salida |
| BCLK | 21 | Salida |
| MCLK | 23 | Salida |

| Imagen | LRCLK | BCLK | MCLK |
|---|---:|---:|---:|
| i2s44100.hex | 44 100 Hz | 2 822 400 Hz | 11 289 600 Hz |
| i2s48000.hex | 48 000 Hz | 3 072 000 Hz | 12 288 000 Hz |

Son [valores calculados](../results/audio.json) a partir de la configuración de PLL4 y SAI1. [audio_policy.rt](audio_policy.rt) comprueba por contrato la selección de parámetros, orden del patrón estéreo y máscaras de error. Una tasa no admitida se rechaza antes de escribir. La prueba negativa cambia el numerador de 672 a 673 para 48 kHz y debe fallar. [audio_test.py](audio_test.py) prueba ambos HEX desde su entrada IVT, inspecciona los descriptores e inyecta un bloque correcto, uno con canales intercambiados y un error DMA. No simula la forma de onda eléctrica.

Para la prueba física apaga la placa y desconecta todo, incluido el Audio Shield. Une únicamente los pines 7 y 8. Usa una placa de pruebas y carga una imagen. El LED del pin 13 se enciende si el diagnóstico detecta por primera vez 128 tramas consecutivas en memoria con 0x1357 a la izquierda y 0x2468 a la derecha sin errores detectados. Si no enciende, revisa el puente y mide los relojes. Al encenderse queda fijo. No comprueba la continuidad a largo plazo. Evita conectar amplificadores, bocinas o audífonos a este patrón de prueba.

El ejemplo usa PLL4 en exclusiva y reserva por diseño dos buffers de 512 bytes en OCRAM con líneas exclusivas. TX comienza en 0x20260000 y RX en 0x20260200. El arranque mantiene libre esa región y utiliza la pila en otra zona. eDMA 0 transmite y eDMA 1 recibe. TX transmite de forma circular. RX captura 256 medias palabras con DREQ. El [gestor DMA](DMA.md) detiene ambas rutas antes de que la CPU inspeccione el bloque. Las variantes [stream44100 y stream48000](DMA.md) alternan dos mitades por dirección con devolución explícita y detección de retrasos. La configuración de códecs externos como el SGTL5000 por I²C no forma parte del diagnóstico.

## Ethernet nativo

[enet.rt](enet.rt) configura ENET1 y las conexiones dedicadas al DP83825I. Utiliza PLL6, reloj RMII, alimentación y reset del PHY y gestión MDIO. [enet.s](enet.s) coordina las esperas acotadas y consulta dos veces el estado para limpiar la indicación latente. Este ejemplo requiere la Teensy 4.1 con PHY y el conector Ethernet con magnéticos adecuados. No sirve para la variante sin Ethernet.

Con `out/enet.hex`, el LED del pin 13 debe quedar encendido con enlace y apagado sin enlace. Un parpadeo rápido indica error de PLL, MDIO o identificación. Si el temporizador no arranca, el ejemplo se detiene. No transmite tramas. En la simulación se inyectaron las respuestas de identificación, ausencia de PHY, enlace y desconexión. Prueba primero con un switch de laboratorio y comprueba ambos extremos del cable.

[frames.rt](frames.rt) se compila como objeto independiente. Configura el MAC en dúplex completo y prepara descriptores clásicos para una trama RX y una TX en OCRAM. Requiere que el controlador esté detenido, que ya se haya negociado velocidad y dúplex, una MAC válida y que el enlazador del usuario reserve la zona 0x20270000 a 0x20270DFF sin caché. Los descriptores están en 0x20270000 y 0x20270040. Los buffers de 1536 bytes comienzan en 0x20270100 y 0x20270800. Solo el propietario CPU puede modificar un buffer. El llamador llena el TX antes de tx_submit y consume el RX antes de rx_release. Los límites elegidos son 60 a 1514 sin FCS en TX y 64 a 1518 con FCS en RX. No cubren VLAN, jumbo, semidúplex ni recuperación de errores de bus. [network_test.py](network_test.py) comprueba las palabras de control, límites y rechazo de descriptores ocupados. No simula el traslado de datos por DMA. La red IP, los sockets y el intercambio físico de tramas no se han implementado en el ejemplo.

## Cobertura por instancia

La [matriz de 117 bloques](../results/coverage.csv) se deriva de las pruebas, incluidas las lecturas de 25 138 campos con dos patrones complementarios. Los nombres de los registros y campos se toman del catálogo. Los objetos generados para la matriz son exclusivos de las pruebas en memoria emulada.

[channels.py](channels.py) genera operaciones de sondeo de 23 instancias en `out/channels.rt`. Las funciones try_put depositan un valor solamente si hay espacio en el periférico. Cubren ocho UART, cuatro SPI, cuatro I²C en modo maestro con comando de datos, tres SAI en canal 0 y dos USDHC durante una escritura ya iniciada. Las dos funciones ADC poll devuelven cero cuando no hay resultado y el resultado con el bit 31 activo cuando lo hay. Estas funciones requieren una instancia configurada. No inician transacciones completas ni comprueban por sí solas todos los estados de error.

La matriz incluye también PWM, CAN, DMA, USB, temporizadores, memorias, FlexIO y el resto de los bloques. La cobertura de campos y registros permite escribir drivers desde Rattle. Antes de declarar operativo cada protocolo todavía hay que comprobar la inicialización, temporización, transferencias, manejo de errores y liberación de recursos en silicio. El RTOS queda fuera de esta etapa.

Datos de [NXP SVD](https://github.com/nxp-mcuxpresso/mcux-soc-svd/tree/a7d2076d9942a57f23e5e163596b2796ed61eeb5/MIMXRT1062) y [MCUXpresso](https://github.com/nxp-mcuxpresso/mcux-sdk/tree/8a289764d763ad06e0c3a05c885644ed98b970af/devices/MIMXRT1062/drivers), BSD-3-Clause. Mapa de placa según [PJRC](https://www.pjrc.com/store/teensy41.html) y [core_pins.h](https://github.com/PaulStoffregen/cores/blob/master/teensy4/core_pins.h). Consulta también el [manual de referencia](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf).
