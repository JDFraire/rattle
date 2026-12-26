# SYS01 · eDMA y DMAMUX en Teensy 4.1

[Perfiles](dma.py) · [API](gpio_api.rt) · [Adaptador](dma.s) · [IRQ](dma_irq.s) · [Contratos](dma_policy.rt) · [Modelo](dma_model.rt) · [Pruebas](dma_test.py) · [Resultados](../results/dma.json)

**Prototipo en emulación.** Los perfiles de la imagen se generan a partir de la tabla 4-3 y de los capítulos 5 y 6 del [manual NXP IMXRT1060RM Rev. 3](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf#page=52). El firmware se construye sin Teensyduino. El estado de cada reserva protege el canal, su entrada de DMAMUX y los buffers asociados dentro del [gestor común](RECURSOS.md).

## Plan de la imagen dma.hex

| Perfil | Canales eDMA | Fuentes DMAMUX | Operación |
|---|---|---|---|
| 0–31 | El mismo número | Sin selección, inicio con SSRT | Copia de 4 a 512 bytes, múltiplo de 4 |
| 32 | 0 y 1 | 20 y 19 | SAI1 TX circular y RX de un bloque, 256 muestras de 16 bits |
| 33 | 31 | 24 | ADC1 R0, 128 lecturas de 32 bits |
| 34 | 14 y 15 | 70 y 71 | LPUART6 TX y RX, 512 accesos de 8 bits |
| 35 | 16 y 17 | 80 y 79 | LPSPI4 TX y RX, 128 palabras de 32 bits |
| 36 | 2 y 3 | Inicio por software y enlace mayor | Dos copias, cada una de 4 a 512 bytes |
| 37–40 | 0, 1, 2 o 3 | TRIG y A_ON, un PIT del mismo índice | 128 palabras de 32 bits, una cada 24 000 ticks |

La imagen de copia arranca únicamente el canal 0. Las pruebas ejercitan los demás perfiles del mismo ELF. Los diagnósticos I²S usan el perfil 0 de sus propias imágenes. Los perfiles 32–35 admiten también `dma_stream`. ADC1, LPUART6 y LPSPI4 habilitan el bit de solicitud después de SERQ y lo retiran antes de comprobar HRS. El cliente debe configurar formato, módulo, relojes y disparos antes de armar. Armar RX antes de TX en dúplex. Se prueban accesos al control de solicitudes y datos sintéticos, quedan por comprobar las transacciones del periférico real.

En el perfil 36 armar el destino 3 antes del origen 2. El enlace MAJORELINK activa el canal 3 cuando termina la primera copia. Los dos pares de buffers son independientes. Parar primero 2 y después 3. Un destino ocupado impide repetir el enlace. Los perfiles 37–40 reservan el bloque PIT en exclusiva, comprueban los cuatro temporizadores, guardan MCR y LDVAL y restauran la configuración al detenerse. Cada transferencia exige 512 bytes. La frecuencia de entrada de PIT determina el periodo real.

El generador limita el origen y destino a registros y buffers fijos. La dirección de la mitad superior de los datos SAI corresponde al formato de audio del diagnóstico. La clave de fuente incluye el selector DMAMUX. El arranque inspecciona también las 32 entradas y rechaza otra selección de la misma fuente incluso con ENBL en cero. El valor interno 0 indica una copia iniciada por software. No se ofrece la fuente física 0 de FlexIO en este perfil.

## Secuencia para un cliente

1. Solicitar `resource_claim(profile)`. Un resultado de cero indica conflicto o fallo. Sin una clave vigente no se puede operar el canal.
2. Con el canal en reposo, obtener `dma_buffer(profile, key, channel, side)`. El lado 0 es origen y el 1 destino. Se devuelve cero para un FIFO o un acceso denegado. Preparar los datos antes de iniciar y dejar de usar cualquier dirección obtenida cuando DMA tome posesión.
3. En la imagen DMA se puede registrar `dma_listen(profile, key, channel, priority)` antes de iniciar. Las prioridades admitidas son 0, 16, …, 240. El usuario debe habilitar las interrupciones del núcleo para recibirlas. El diagnóstico de copia usa sondeo con PRIMASK activo.
4. Llamar a `dma_start(profile, key, channel, bytes)`. Un 1 indica armado, 0 rechazo previo y 4 preparación incompleta que requiere `dma_stop`. Para una ruta periférica se pasan 512 bytes. En SAI1 el cliente habilita las solicitudes después de armar ambas direcciones. En ADC, UART y SPI lo hace el adaptador.
5. Consultar `dma_poll(profile, key, channel)`. Devuelve 0 si la operación no está disponible, 1 mientras avanza, 2 tras DONE sin START ni ACTIVE y 3 ante error del canal. TX circular continúa hasta la parada. `dma_events` consume una notificación acumulada del canal. Varios eventos se pueden agrupar.
6. Desactivar primero el origen externo y, en SAI1, ambas direcciones. Llamar a `dma_stop(profile, key, channel)` tanto al terminar como al cancelar. Un 4 exige reintentar con un límite propio. Un 0 indica rechazo o ausencia de operación. Un 1 confirma reposo y un 3 confirma reposo con error. Descartar los datos ante error o cancelación. Solo confiar en un bloque recibido después de un 2 de sondeo seguido de un 1 de parada. El cierre descarta notificaciones sin leer.
7. Leer el destino tras recuperar su dirección, retirar suscripciones con `dma_unlisten` y devolver la reserva con `resource_release`. El gestor rechaza el cierre de un perfil con transferencias o suscripciones vivas. Si vence el plazo con START, ACTIVE o una solicitud pendiente, conservar la reserva. No volver a utilizar los datos.

La cancelación deja terminar una operación en curso. No usa HALT ni CX globales. Deshabilita la entrada antes de cambiar SOURCE y comprueba la lectura de vuelta. CERQ, CINT, CERR y CDNE se escriben como comandos de 8 bits para un solo canal. La pérdida de reloj bloquea los accesos al motor hasta recuperar la compuerta. No se intenta solucionar un error global del controlador modificando canales vecinos.

## Doble buffer y scatter/gather

Cada canal de periférico usa dos mitades de 256 bytes. Preparar ambas mitades TX antes de llamar a `dma_stream(profile, key, channel)`. Se aplican las mismas condiciones y códigos de inicio de `dma_start`. Solo un consumidor por canal puede conservar un puntero. El protocolo es cooperativo.

1. A empieza con ESG y un enlace a B. El segundo descriptor es terminal, con DREQ. Ambos llevan un identificador en MAJORLINKCH y MAJORELINK desactivado.
2. `dma_take(profile, key, channel)` devuelve cero mientras no haya una mitad disponible. Un puntero válido pertenece a la CPU hasta su devolución o el cierre. En RX se permite leer y en TX escribir. El identificador del descriptor y su estado deciden la entrega. Una notificación de IRQ puede agrupar eventos.
3. Llamar a `dma_submit(profile, key, channel, address)` con la dirección exacta recibida. Un 1 confirma el enlace a la mitad devuelta. Un 0 rechaza la operación. Un 4 exige cerrar y descartar el bloque. El adaptador publica DLASTSGA, activa ESG y comprueba la aceptación mediante CSR e identificador, según IMXRT1060RM §6.4.7.3.1.
4. Mientras la CPU retiene A, B agota su contador sin volver a A. Si la devolución llega tarde, DREQ deshabilita el canal. Un 2 de `dma_poll` en este modo significa fin de la cadena por falta de reposición. Un 3 indica error. Detener solicitudes, devolver el canal con `dma_stop` y reiniciar el flujo. El contenido de un bloque parcial se descarta.

Los diagnósticos `stream44100.hex` y `stream48000.hex` usan el puente 7–8. Comprueban 32 mitades RX de 64 tramas estéreo cada una y atienden TX en paralelo. Con PCM16 estéreo el intervalo teórico por mitad es de 1.451 ms y 1.333 ms respectivamente. El FIFO, la latencia de servicio y la carga del bus reducen el tiempo disponible. La prueba emulada avanza en límites de bloque y no mide ese margen.

## Memoria y concurrencia

| Región de OCRAM reservada | Uso |
|---|---|
| 0x20250000–0x20257fff | Dos buffers privados de 512 B por canal |
| 0x20258000–0x202587ff | Dos descriptores de 32 B por canal, alineados y limpios antes del primer enlace |
| 0x20260000–0x202603ff | TX y RX de SAI1, 512 B cada uno |

El enlazador de otra aplicación debe reservar estas regiones. Los buffers no comparten líneas de caché. Con CCR.DC activo se exige CTR.DminLine de 32 bytes. Antes de armar, el adaptador limpia TX y limpia e invalida RX. Tras recibir, invalida RX antes de dar acceso a la CPU. Una copia parcial conserva el resto de su última línea. Cada devolución mantiene solo las ocho líneas de la mitad indicada. Se usan DSB e ISB y los [registros de mantenimiento de Cortex-M7](https://support.arm.com/documentation/dui0646/c/Cortex-M7-Peripherals/Cache-maintenance-operations). No cambiar la caché ni la MPU durante una operación. Un cambio detectado bloquea el acceso y conserva la reserva. Restaurar el modo anterior antes de reintentar el cierre, descartando los datos.

La imagen opcional `dma_cached.hex` comprueba la geometría de 32 KiB, cuatro vías y 256 conjuntos al arrancar en frío. Invalida por conjunto y vía antes de habilitar D-cache. Si ya estaba habilitada la conserva. El resto de imágenes hereda el estado de la caché. El [modelo de memoria](dma_stream_test.py) separa vistas CPU y DMA por líneas, sin simular reemplazos, especulación ni arbitraje de bus.

Cada llamada conserva PRIMASK. El vector n atiende los canales n y n+16, con una sola prioridad compartida. La primera suscripción adquiere también el vector 16 de error con prioridad 128. SEEI se activa al armar cada canal suscrito. La ISR enmascara con CEEI solo errores habilitados y propios, registra una notificación y conserva el fallo para sondeo y cierre. El último usuario restaura las prioridades iniciales. Sin suscripciones se usa sondeo. No se borra HALT global automáticamente. Las claves y punteros son transferibles entre clientes cooperativos. El código privilegiado puede eludir el gestor.

## Evidencia por criterio

| Criterio | Resultado y límite |
|---|---|
| 01 Registros | 416 entradas contrastadas con el catálogo. Se verifican direcciones, anchos y permisos de los campos usados |
| 02 Relojes | CCGR5 y pérdida de compuerta en emulación. Faltan frecuencias y estabilidad reales |
| 03 Pines | Copia sin pines. SAI1 conserva la ruta de [I²S](README.md). Faltan pruebas eléctricas |
| 04 Apertura y cierre | Rechazo de clave caducada, doble uso y fallo de lectura de DMAMUX. La reserva persiste durante el drenaje |
| 05 Operaciones | Copia, FIFO, TX circular, doble buffer ESG, enlace 2→3 y PIT 0–3. Descriptores fijos |
| 06 Interrupciones | 16 parejas con eventos simultáneos, prioridades incompatibles y cierres alternos. IRQ 16 y errores simultáneos. Entradas sintéticas, falta latencia física |
| 07 Propiedad | 32 canales armados a la vez en el modelo. Guardas del destino, fin de bloque y cancelación. [4 096 copias con caché y 896 entregas de mitades](../results/dma_stream.json) |
| 08 Fallos | START pendiente, ACTIVE, HRS, reloj perdido y error tardío. Cada función retorna sin bucle de espera por hardware |
| 09 Contratos | Diez políticas totales y siete funciones de modelo. Ocho mutaciones se rechazan en [theorem](contracts.py). Se comprueba también typing |
| 10 Emulación | [Copia y rutas](../results/dma.json), [audio](../results/audio.json) y ejecución del HEX contrastado con ELF |
| 11 Placa | Pendiente. Medir cancelación, latencia, caudal y errores con carga real |
| 12 Rendimiento | [Funciones puras](../results/dma_compare.json) comparadas con C++ en emulación. [Ciclo completo](../results/dma_cycle.json) con adaptador común. Quedan ciclos de reloj y consumo |

La prueba del [modelo](dma_model.rt) establece las condiciones de posesión, la devolución tras desconectar, los límites aritméticos de la región y la conservación de una reserva ocupada. Presupone una máscara correcta y las observaciones de hardware indicadas. La [verificación complementaria](dma_equivalence.py) interpreta por separado el MIR y los bytes Thumb enlazados de cada decisión pura. Busca con Z3 una entrada de 32 bits que produzca resultados distintos. Exige ausencia de contraejemplos y comprueba que cambiar el código de error sí produce uno. Cubre diez funciones en las dos imágenes DMA y ocho en las cuatro imágenes de audio. Depende del lector de MIR, Capstone, la semántica parcial implementada y Z3. Quedan fuera de la equivalencia los descriptores, el ensamblador de acceso a registros, los efectos de las ISR, las carreras del bus y el comportamiento físico.

## Reproducción y rendimiento

Usar el [entorno del proyecto](README.md). Para el control C++ se requiere el SDK de referencia. Las pruebas principales no lo enlazan.

```sh
make dma-test
make verify
make dma-compare
cmp out/dma_compare.json ../results/dma_compare.json
cmp out/dma_cycle.json ../results/dma_cycle.json
# Dependencias adicionales de la comprobación de equivalencia
python3 -m pip install capstone==5.0.9 z3-solver==5.5.0.0
make dma-equivalence
```

El [comparador](dma_compare.py) confronta el MIR general, la [especialización](dma_lower.py) y un [control C++](dma_control.cpp) con GCC ARM 15.2.1 en -O2, -O3 y -Os. La especialización exige una expresión pura reconocida y conserva el emisor general si cambia. Se cuentan las instrucciones ejecutadas hasta el retorno y el tamaño del símbolo. Se excluyen el acceso MMIO y la entrada a la función.

| Decisión | Casos | Instrucciones Rattle | Mejor C++ | Bytes Rattle / C++ |
|---|---:|---:|---:|---:|
| Estado | 1 536 | 4–7 | 4–7 | 22 / 22 |
| Reposo | 1 536 | 7 | 7 | 16 / 18 |
| Ruta | 784 | 2–5 | 5 | 14 / 14 |
| Longitud | 1 578 | 4–9 | 4–10 | 22 / 28 |

Los cuatro casos usan cero bytes adicionales de pila en ambas implementaciones optimizadas. La consulta de estado conserva el empate con una prueba de error y una comparación enmascarada. Eliminar la comprobación de START o ACTIVE alteraría el contrato. Reposo aprovecha el acarreo de la negación para detectar cero. La ruta de software retorna directamente. En longitud se compara el tamaño fijo sin materializar un booleano intermedio. La comparación falla si alguna muestra supera el mejor conteo de C++.

### Ciclo completo en emulación

[Medición](dma_cycle.py) desde la reserva hasta la liberación. El adaptador, el registro y los eventos emulados son idénticos, se sustituyen las diez políticas por [funciones C++](dma_control.cpp) a tres niveles de optimización. Se cuentan instrucciones Thumb ejecutadas por la CPU. El modelo de transferencia y el procesamiento de muestras del cliente se excluyen. Esta comparación aísla las políticas dentro del mismo driver. No predice el rendimiento de Teensyduino ni el tiempo físico de la caché.

| Operación | D-cache | Rattle | Mejor C++ | Ahorro |
|---|---|---:|---:|---:|
| Copia de 512 B | Apagada | 1136 | 1139 | 3 |
| Copia de 512 B | Activa | 1358 | 1366 | 8 |
| RX de dos mitades | Apagada | 2176 | 2194 | 18 |
| RX de dos mitades | Activa | 2499 | 2524 | 25 |

La imagen de copia ocupa 13 776 B y el gestor usa 720 B de estado, aparte de buffers y pila. El máximo observado de pila en estos cuatro casos fue de 168 B. La variante de arranque con caché ocupa 13 856 B.

### Validación pendiente en placa

Para la prueba física emplear una placa de laboratorio con el firmware anterior respaldado. Comprobar con instrumentación la llegada a `dma_pass` tras verificar 128 palabras. No hay salida USB ni LED en la imagen de copia. Para I²S seguir el [procedimiento de puente](README.md) y repetir ambas tasas con analizador lógico. Mantener abiertos los criterios físicos.
