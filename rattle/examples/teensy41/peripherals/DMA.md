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

El programa de arranque ejecuta únicamente la copia del canal 0. Los ensayos llaman al resto de perfiles del mismo ELF. Los dos HEX de I²S usan el perfil 0 de su propia imagen con canales 0 y 1. UART, SPI y ADC tienen pruebas del descriptor y de la ruta. El controlador correspondiente debe configurar el formato, el disparo y la generación de solicitudes. La tabla no acredita una transacción física.

El generador limita el origen y destino a registros y buffers fijos. La dirección de la mitad superior de los datos SAI corresponde al formato de audio del diagnóstico. La clave de fuente incluye el selector DMAMUX. El arranque inspecciona también las 32 entradas y rechaza otra selección de la misma fuente incluso con ENBL en cero. El valor interno 0 indica una copia iniciada por software. No se ofrece la fuente física 0 de FlexIO en este perfil.

## Secuencia para un cliente

1. Solicitar `resource_claim(profile)`. Un resultado de cero indica conflicto o fallo. Sin una clave vigente no se puede operar el canal.
2. Con el canal en reposo, obtener `dma_buffer(profile, key, channel, side)`. El lado 0 es origen y el 1 destino. Se devuelve cero para un FIFO o un acceso denegado. Preparar los datos antes de iniciar y dejar de usar cualquier dirección obtenida cuando DMA tome posesión.
3. En la imagen DMA se puede registrar `dma_listen(profile, key, channel, priority)` antes de iniciar. Las prioridades admitidas son 0, 16, …, 240. El usuario debe habilitar las interrupciones del núcleo para recibirlas. El diagnóstico de copia usa sondeo con PRIMASK activo.
4. Llamar a `dma_start(profile, key, channel, bytes)`. Un 1 indica armado, 0 rechazo previo y 4 preparación incompleta que requiere `dma_stop`. Para una ruta periférica se pasan 512 bytes. El consumidor habilita las solicitudes del periférico después del armado.
5. Consultar `dma_poll(profile, key, channel)`. Devuelve 0 si la operación no está disponible, 1 mientras avanza, 2 tras DONE sin START ni ACTIVE y 3 ante error del canal. TX circular continúa hasta la parada. `dma_events` consume una notificación acumulada del canal. Varios eventos se pueden agrupar.
6. Desactivar primero el origen periférico. Llamar a `dma_stop(profile, key, channel)` tanto al terminar como al cancelar. Un 4 exige reintentar con un límite propio. Un 0 indica rechazo o ausencia de operación. Un 1 confirma reposo y un 3 confirma reposo con error. Descartar los datos ante error o cancelación. Solo confiar en un bloque recibido después de un 2 de sondeo seguido de un 1 de parada. El cierre descarta notificaciones sin leer.
7. Leer el destino tras recuperar su dirección, retirar suscripciones con `dma_unlisten` y devolver la reserva con `resource_release`. El gestor rechaza el cierre de un perfil con transferencias o suscripciones vivas. Si vence el plazo con START, ACTIVE o una solicitud pendiente, conservar la reserva. No volver a utilizar los datos.

La cancelación deja terminar una operación en curso. No usa HALT ni CX globales. Deshabilita la entrada antes de cambiar SOURCE y comprueba la lectura de vuelta. CERQ, CINT, CERR y CDNE se escriben como comandos de 8 bits para un solo canal. La pérdida de reloj bloquea los accesos al motor hasta recuperar la compuerta. No se intenta solucionar un error global del controlador modificando canales vecinos.

## Memoria y concurrencia

Cada canal dispone de dos mitades de 512 B en la región 0x20250000–0x20257fff. SAI1 usa 0x20260000–0x202603ff. Se deben mantener libres estas regiones de OCRAM al enlazar otra aplicación. Las zonas de audio, Ethernet y pila no se superponen. El perfil exige D-cache apagada durante toda la operación y comprueba CCR. Antes de utilizar una aplicación que habilite la caché habrá que definir regiones MPU o limpieza e invalidación de líneas, con pruebas de coherencia. Una barrera DSB por sí sola no resuelve la coherencia.

Cada llamada conserva PRIMASK. El vector n atiende los canales n y n+16, con una sola prioridad compartida. Solo se reconocen las banderas registradas en esa pareja. El último usuario restaura la prioridad inicial. El vector 16 de errores queda fuera de este perfil. El software lee ERR en sondeo y durante la parada. Las claves y punteros son transferibles entre clientes cooperativos. El código privilegiado puede eludir el gestor.

## Evidencia por criterio

| Criterio | Resultado y límite |
|---|---|
| 01 Registros | 396 entradas contrastadas con el catálogo. Se verifican direcciones, anchos y permisos de los campos usados |
| 02 Relojes | CCGR5 y pérdida de compuerta en emulación. Faltan frecuencias y estabilidad reales |
| 03 Pines | Copia sin pines. SAI1 conserva la ruta de [I²S](README.md). Faltan pruebas eléctricas |
| 04 Apertura y cierre | Rechazo de clave caducada, doble uso y fallo de lectura de DMAMUX. La reserva persiste durante el drenaje |
| 05 Operaciones | Copia por software, bloques de FIFO y TX circular de audio. Quedan disparo periódico, encadenamiento y scatter/gather |
| 06 Interrupciones | 16 parejas con eventos simultáneos, prioridades incompatibles y cierres alternos. Entrada sintética en emulador. Faltan IRQ de error y latencia física |
| 07 Propiedad | 32 canales armados a la vez en el modelo. Guardas del destino, fin de bloque y cancelación. Faltan caché activa y doble buffer continuo |
| 08 Fallos | START pendiente, ACTIVE, HRS, reloj perdido y error tardío. Cada función retorna sin bucle de espera por hardware |
| 09 Contratos | Ocho políticas totales y cuatro funciones de modelo. Cinco mutaciones se rechazan en [theorem](contracts.py). Se comprueba también typing |
| 10 Emulación | [Copia y rutas](../results/dma.json), [audio](../results/audio.json) y ejecución del HEX contrastado con ELF |
| 11 Placa | Pendiente. Medir cancelación, latencia, caudal y errores con carga real |
| 12 Rendimiento | [Funciones puras](../results/dma_compare.json) comparadas con C++ en emulación. Quedan driver completo, ciclos y consumo |

La prueba del [modelo](dma_model.rt) establece las condiciones de posesión, la devolución tras desconectar, los límites aritméticos de la región y la conservación de una reserva ocupada. Presupone una máscara correcta y las observaciones de hardware indicadas. No demuestra la correspondencia de los descriptores generados, el código Thumb, las carreras con el bus ni el comportamiento de la placa.

## Reproducción y rendimiento

Usar el [entorno del proyecto](README.md). Para el control C++ se requiere el SDK de referencia. Las pruebas principales no lo enlazan.

```sh
make dma-test
make verify
make dma-compare
cmp out/dma_compare.json ../results/dma_compare.json
```

El [comparador](dma_compare.py) confronta el MIR general, la [especialización](dma_lower.py) y un [control C++](dma_control.cpp) con GCC ARM 15.2.1 en -O2, -O3 y -Os. La especialización exige una expresión pura reconocida y conserva el emisor general si cambia. Se cuentan las instrucciones ejecutadas hasta el retorno y el tamaño del símbolo. Se excluyen el acceso MMIO y la entrada a la función.

| Decisión | Casos | Instrucciones Rattle | Mejor C++ | Bytes Rattle / C++ |
|---|---:|---:|---:|---:|
| Estado | 1 536 | 4–7 | 4–7 | 22 / 22 |
| Reposo | 1 536 | 7 | 7 | 16 / 18 |
| Ruta | 784 | 2–5 | 5 | 14 / 14 |
| Longitud | 1 578 | 4–9 | 4–10 | 22 / 28 |

Los cuatro casos usan cero bytes adicionales de pila en ambas implementaciones optimizadas. La consulta de estado conserva el empate con una prueba de error y una comparación enmascarada. Eliminar la comprobación de START o ACTIVE alteraría el contrato. Reposo aprovecha el acarreo de la negación para detectar cero. La ruta de software retorna directamente. En longitud se compara el tamaño fijo sin materializar un booleano intermedio. La comparación falla si alguna muestra supera el mejor conteo de C++.

La imagen de copia ocupa 11 744 B y el gestor usa 508 B de estado, aparte de buffers y pila. Para la prueba física emplear una placa de laboratorio con el firmware anterior respaldado. Comprobar con instrumentación la llegada a `dma_pass` tras verificar 128 palabras. No hay salida USB ni LED en la imagen de copia. Para I²S seguir el [procedimiento de puente](README.md) y repetir ambas tasas con analizador lógico. Mantener abiertos los criterios físicos.
