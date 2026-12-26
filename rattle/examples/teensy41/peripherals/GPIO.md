# GPIO nativo en Teensy 4.1

[Seguimiento](../PENDIENTES.md) · [Auditoría](../PERIFERICOS.md) · [Criterios](../CRITERIOS.md) · [Resultados](../results/gpio.json)

**IO01 e IO02A · Prototipo · 26 de diciembre de 2026.** Cada fila representa dos rutas alternativas para los mismos pines. La API directa selecciona la ruta al generar el driver. El [gestor compartido](GPIO_COMPARTIDO.md) permite elegir el banco al reservar y exige una clave por pin. Las 110 combinaciones se ejercitan por separado en Unicorn. El diagnóstico simple usa los pines 2 y 13. El compartido añade el pin 0. Cada cierre físico requiere su propia ficha de instancia, modo y revisión de placa.

| Banco normal | Banco rápido | Pines | Diagnóstico |
|---|---|---:|---|
| GPIO1 | GPIO6 | 20 | Objeto Thumb |
| GPIO2 | GPIO7 | 13 | Objeto y LED en pin 13 |
| GPIO3 | GPIO8 | 9 | Objeto Thumb |
| GPIO4 | GPIO9 | 13 | Objeto y entrada en pin 2 |

Se excluyen GPIO5 y GPIO10 del mapa digital 0–54. Los pines 42–47 comparten la microSD y 48–54 las huellas de memoria. El generador los bloquea salvo autorización explícita con `--shared`. No usar esa opción con recursos ocupados. El contraste opcional con el núcleo de PJRC comprueba pad, banco rápido y bit de los 55 pines.

## Reproducir

Desde esta carpeta, con el [entorno bare y las dependencias de prueba](README.md) y GNU Binutils ARM 2.40. Registrar `git rev-parse HEAD` y comparar los SHA-256 de ambos HEX con [gpio.json](../results/gpio.json).

```sh
make gpio-test
(cd .. && bash prepare.sh bare-proof)
make verify
```

Para el control opcional, instalar también los archivos de PJRC en el mismo SDK y ejecutar por separado lo siguiente.

```sh
(cd .. && bash prepare.sh firmware)
make gpio-compare
cmp out/gpio_compare.json ../results/gpio_compare.json
```

## API y propiedad

[El ejemplo en Rattle](gpio_irq.rt) usa la [plantilla de cada pin](gpio_pin.rt.in) y las [políticas puras](gpio_policy.rt). Los comandos siguientes generan el objeto de cada variante. El Makefile añade el vector apropiado y enlaza con el arranque bare.

```sh
python3 pac.py driver gpio_irq.rt --name gpio --gpio 2 --gpio 13
python3 pac.py driver gpio_irq.rt --name gpio_fast --fast-gpio 2 --fast-gpio 13
```

Sustituir N por el pin. Las operaciones son `unsafe`, no bloqueantes y sin sondeo en bucle. Salvo las excepciones de la tabla, devuelven 1 al aceptar y 0 al rechazar. Un éxito de escritura indica que se emitió la operación, sin garantía del nivel eléctrico.

| Función | Valores y comportamiento |
|---|---|
| `pinN_open(mode)` | 0 entrada flotante, 1 pull-up, 2 pull-down. 3/4 salida push-pull baja/alta. 5/6 drenador abierto bajo/liberado. Las entradas usan histéresis y los pulls son de 100 kΩ nominales |
| `pinN_read()` | Muestra PSR como 0/1. Devuelve 2 si la ruta está inactiva o configurada como salida |
| `pinN_write(action)` | 0 baja, 1 alta, 2 invierte. Una escritura al alias CLEAR, SET o TOGGLE |
| `pinN_toggle_raw()` | Sin retorno ni comprobaciones. Solo con salida ya abierta y propiedad garantizada |
| `pinN_arm(trigger)` | Solo entrada. 0 nivel bajo, 1 alto, 2 flanco ascendente, 3 descendente, 4 ambos. El nivel activo puede volver a dispararse |
| `pinN_take()` | 1 al reconocer la bandera propia habilitada, 0 si no la hay o si la ruta está inactiva. Una bandera puede agrupar varios flancos |
| `pinN_disarm()` | Enmascara la fuente y limpia su bandera. Mantiene el modo del pin |
| `pinN_close()` | Enmascara, cambia a entrada sin pull ni excitación y limpia la bandera. Deja el mux en GPIO y las compuertas compartidas habilitadas. Una segunda llamada devuelve 0 |

Reservar en una misma invocación todos los pines, incluidos los de otros protocolos. El [generador](pac.py) rechaza solicitudes duplicadas, incluso entre bancos. El propietario serializa cambios de configuración y operaciones de lectura-modificación-escritura compartidas. Antes de cambiar de banco debe cerrar el anterior y deshabilitar su IRQ. El control de ruta detecta pérdidas de reloj, mux, selección de banco y pad desactivado. Un tercero que reprograme registros directamente puede saltarse las reservas. Para compartir recursos entre clientes usar el [gestor y su API](GPIO_COMPARTIDO.md). Las llamadas directas presuponen uso exclusivo externo al gestor.

## Ficha de aceptación

| N.º | Estado | Evidencia y límites |
|---|---|---|
| 01 | Parcial | El [catálogo NXP](catalog.py) valida direcciones y permisos. [Pruebas](gpio_test.py) de acceso de 32 bits, PSR de lectura, alias de escritura, ISR W1C y rechazo de dirección no autorizada. [Mapa de 88 registros contrastado](GPIO_COMPARTIDO.md) con IMXRT1060RM rev. 3. Falta cotejar la revisión física y sus erratas |
| 02 | Parcial | CCGR4 para IOMUXC y GPR, CCGR1/0/2/3 para GPIO1/2/3/4. Las rutas rápidas dependen del dominio del núcleo. Se comprueba lectura de compuertas y fallo al activarlas. Sin cambio de PLL ni medida de frecuencia |
| 03 | Parcial | ALT5 y GPR26–29, siete modos por ruta, reserva única y bits vecinos. Pendientes niveles, resistencias, transitorios y cargas |
| 04 | Parcial | Apertura, reconfiguración, cierre, reapertura, dos fallos de reloj inyectados y liberación del LED en fallo parcial. [Compuertas compartidas](GPIO_COMPARTIDO.md) con recuento de usuarios y restauración. Falta prueba en frío |
| 05 | Emulado | Lectura, escritura, inversión, precarga antes de habilitar salida, rechazo de dirección incompatible y parámetros inválidos. Operaciones inmediatas sin cola ni cancelación |
| 06 | Parcial | Cinco disparadores por entrada, ICR1/2, EDGE_SEL, IMR e ISR. [Diagnóstico](gpio_irq.s) con IRQ 86 o 157, prioridad 0x80, vector, servicio y apagado. [Arbitraje de nueve vectores](GPIO_COMPARTIDO.md) emulado. Faltan preempción y latencia real |
| 07 | N/A en este perfil | Operaciones escalares por CPU, sin buffers ni motor DMA. El muestreo temporizado o la generación por DMA requieren otro perfil |
| 08 | Emulado | Argumentos inválidos sin MMIO, denegación al perder ruta, compuerta o dirección. Sin esperas en el driver. Una línea flotante o desconectada puede parecer válida. Sin manejo de BusFault |
| 09 | Parcial | Cinco funciones totales para pad, precarga, disparador, evento y lectura. [Pruebas](contracts.py) con theorem y typing y mutación de pull-up a pull-down rechazada por la segunda poscondición. Tres [políticas GPIO](gpio_owner.rt) y [contratos de propiedad compartidos](RECURSOS.md) verificados. Quedan fuera MMIO, gestor completo, arranque, emisor y binario |
| 10 | Emulado | [Objetos y HEX](../results/gpio.json) comparados con ELF. Se inyectan PSR, ISR y fallos de reloj. Se modelan alias DR e ISR W1C. La prueba llama al vector con retorno sintético. No reproduce detección eléctrica, apilado de excepción ni entrega automática del NVIC |
| 11 | Pendiente | Banco físico descrito abajo. Ninguna placa probada |
| 12 | Parcial | [Control de instrucciones y pila](../results/gpio_compare.json). Faltan tiempo, dispersión y consumo medidos a igualdad de carga y reloj |

### Comparación del pin 13

[Medición reproducible](gpio_compare.py) sobre el objeto Thumb de GPIO7 con la salida o entrada ya configurada. La operación directa usa [digitalToggleFast](gpio_control.cpp) con una barrera DSB añadida para igualar el contrato. Las operaciones con comprobaciones usan un control C++ específico con las mismas validaciones y barreras. Se usan los encabezados de Teensyduino 1.62 y GCC ARM 15.2.1. En estos ejemplos -O2 y -O3 empatan y -Os no mejora sus resultados.

| Operación exitosa | Rattle sin optimizar | Rattle actual | Mejor control C++ | Bytes de texto Rattle / control |
|---|---:|---:|---:|---:|
| Inversión directa | 57 | 4 | 5 | 20 / 20 |
| Escritura baja validada | 439 | 31 | 33 | 120 / 124 |
| Escritura alta validada | 448 | 31 | 36 | 120 / 124 |
| Inversión validada | 451 | 31 | 36 | 120 / 124 |
| Lectura baja validada | 444 | 26 | 29 | 96 / 100 |
| Lectura alta validada | 442 | 26 | 29 | 96 / 100 |

Los conteos incluyen el retorno. Cada tamaño corresponde al texto enlazado por función, incluidas sus constantes y dependencias. Las tres escrituras comparten la misma función. La columna inicial desactiva ambas optimizaciones. La [revisión anterior](https://github.com/JDFraire/rattle/commit/ca794feb22869762e1b1125f7ba1c3b630d1d401) ya tenía la primera optimización y registraba 399 instrucciones para la inversión validada.

[El emisor](native.py) carga dirección y máscara juntas con LDRD desde constantes en flash. La escritura al periférico sigue siendo de 32 bits. El [especializador](gpio_lower.py) recorre las ramas del MIR previamente validado, conserva las lecturas y comprueba la forma de cada salida antes de emitir las guardas. Elige el código general si no reconoce el caso. Las [pruebas](gpio_test.py) contrastan resultados y secuencias de accesos con la versión sin optimizar en las 110 rutas. Los cambios del emisor permanecen fuera del teorema.

**Límites y empates observados**

- Las rutas optimizadas y el mejor control usan 0 B adicionales de pila, el mínimo para esta medida.
- La inversión directa emplea una carga doble, una escritura, una barrera y el retorno. La [alternativa compacta](gpio_compact.s) reduce el texto de 20 a 16 B y necesita una quinta instrucción. Se priorizó el conteo de instrucciones hasta medir ciclos y caché en placa. Integrar la función en el llamador o reservar registros entre llamadas cambiaría el ensayo.
- Un argumento inválido cuesta 4 instrucciones en ambos casos. Se comprueba el límite, se ramifica, se devuelve cero y se retorna. Rechazar por reloj cuesta 8 en lectura y 10 en escritura. La carga doble ahorra trabajo en las guardas posteriores, pero en este rechazo solo se usa la primera dirección. Conservar la salida temprana evita tocar un periférico sin reloj.
- El [informe completo](../results/gpio_compare.json) incluye errores y tres opciones del compilador. `make gpio-compare` falla si se pierde la ventaja en un caso exitoso, si se excede el costo del control en un rechazo, pila o tamaño, o si cambia el orden observado de MMIO y barreras.

La comparación excluye la llamada exterior, la inicialización y la entrega de interrupciones. Quedan pendientes ciclos, latencia, consumo y dispersión de cada variante. La carga doble puede cambiar el costo de leer constantes desde flash.

### Prueba física pendiente

1. Guardar el programa previo. Usar una Teensy 4.1 de laboratorio desbloqueada, sin accesorios, registrar revisión y firmware. Conectar tierra común y una fuente lógica de 0–3.3 V al pin 2. Observar los pines 2 y 13 con analizador lógico. No aplicar 5 V.
2. Cargar por separado `out/gpio.hex` y `out/gpio_fast.hex`. El diagnóstico reserva todo el vector, incluido el compartido por GPIO6–9 en modo rápido. En reposo espera interrupciones. Cada bandera del pin 2 invierte el LED. No hay antirrebote ni USB Serial.
3. Con entrada estable, comprobar tres arranques en frío por imagen. Aplicar 1 000 ciclos de onda cuadrada de 100 Hz al 50 %. Exigir 2 000 transiciones correspondientes en el pin 13 sin extras. Registrar mínimos, mediana, p99 y máximo de latencia por flanco. Repetir durante 10 minutos y subir la frecuencia hasta observar pérdidas.
4. Repetir el control a igual reloj efectivo, caché, carga y prioridad antes de comparar tiempos. Medir por separado pull-up, pull-down, alta impedancia y drenador abierto con carga externa adecuada. Archivar capturas y registrar pines, parámetros, hashes y fallos en la ficha correspondiente.

**Decisión pendiente de validación física.** Véase la [medición de la IRQ compartida](GPIO_COMPARTIDO.md). El control del reloj, la configuración eléctrica y el resultado de la prueba conjunta siguen abiertos.
