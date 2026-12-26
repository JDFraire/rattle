# PIT, GPT y QuadTimer en Teensy 4.1

**IO09, IO13 e IO14 · Prototipo del 26 de diciembre de 2026.** El [diagnóstico](timer_client.rt) se ejecuta sin Teensyduino. [Resultados del HEX](../results/timers.json) · [Comparación](../results/timer_compare.json) · [Criterios](../CRITERIOS.md).

## Elegir un perfil

El [catálogo](timers.py) genera 49 perfiles para 22 contadores. Los identificadores pertenecen a esta imagen. Cada perfil interno prescinde del pin, incluso si el contador tiene salida física. Las alternativas que usan el mismo contador o pin son excluyentes. Cada GPT se reserva completo porque comparte contador, fuente, reinicio y OCR1.

| Perfil | Instancia y ruta | Operación |
|---|---|---|
| 0–3 | PIT, canal 0–3 | Periódica o disparo único, 32 bits descendente |
| 4–5 | GPT1 y GPT2 | Periódica o disparo único, 32 bits ascendente |
| 6–21 | TMR1 a TMR4 en orden, cuatro canales 0–3 por módulo | Periódica o disparo único, 16 bits |
| 22/23, 24/25, 26/27, 28/29 | TMR1.0, 1.1, 1.2 y 2.0 en pines 10, 12, 11 y 13 | Par para captura, impar para salida |
| 30/31, 32/33, 34/35, 36/37 | TMR3.0–3 en pines 19, 18, 14 y 15 | Par para captura, impar para salida |
| 38/39, 40/41 | TMR4.1 y 4.2 en pines 6 y 9 | Par para captura, impar para salida |
| 42, 43 | GPT1 COMPARE3 y COMPARE2 en pines 30 y 31 | Inversión por comparación |
| 44, 45 | GPT2 CAPTURE1 y CAPTURE2 en pines 15 y 40 | Captura libre |
| 46–48 | GPT2 COMPARE1–3 en pines 41, 17 y 16 | Inversión por comparación |

Se excluyen los pads dedicados a memoria y SD. Una selección alternativa de entrada por ENET o XBAR se rechaza sin modificar GPR5 o GPR6. Revisar el circuito del LED en pin 13 y evitar dos salidas conectadas al mismo conductor.

## Contrato del cliente

1. Pedir `key = resource_claim(profile)`. Cero indica rechazo. Conservar la clave hasta devolver el recurso. El [cliente Rattle](timer_client.rt) muestra la apertura y el cierre.
2. Usar `timer_start(profile, key, value, priority)`. Para alarmas y salidas, indicar ticks desde 2 hasta 65 536 en TMR o 4 294 967 295 en PIT y GPT. La recarga es el valor menos uno. Una inversión por evento genera un ciclo cada dos eventos. Para captura, usar 1 en subida, 2 en bajada o 3 en ambos flancos. La prioridad NVIC toma valores de 0 a 240 en pasos de 16 y debe coincidir entre usuarios del vector.
3. Como alternativas, `timer_once` acepta los mismos argumentos en perfiles internos y `timer_pwm(profile, key, low, high)` admite dos intervalos de 2 a 65 536 ticks en las salidas TMR, con prioridad 128. PWM empieza en bajo y alterna COMP1 y COMP2. El periodo nominal es la suma de ambos intervalos.
4. Consultar `timer_count(profile, key)` para el contador crudo. `timer_events(profile, key)` atiende también por sondeo y consume los bits pendientes. `timer_capture(profile, key)` lee la última captura atendida. Cero puede ser una lectura válida. Las lecturas separadas permiten que una captura nueva sustituya a la anterior.
5. Llamar a `timer_stop(profile, key)` antes de `resource_release(profile, key)`, incluso tras el disparo único. Arranque y parada devuelven 1 al completar, 0 al rechazar y 4 si se necesita recuperación. Ante un inicio parcial, detener antes de reutilizar. Si falla el cierre, conservar la clave, restablecer el reloj o resolver la avería y reintentar. El cierre descarta eventos pendientes. Una clave vieja o ajena no permite detener al nuevo dueño.

| Bit en la máscara | Significado |
|---|---|
| 1 | Comparación o fin de intervalo |
| 2 | Captura atendida |
| 4 | Rollover de GPT o llegada de TMR a 0xFFFF durante captura |
| 8 | El mismo evento atendido de nuevo antes del consumo |
| 16 | Falló la desactivación del disparo único. Se conserva el evento y se reintenta sin duplicarlo |

PIT y GPT implementan el disparo único al atender el primer evento. TMR usa además ONCE. Las banderas pueden combinar varios pulsos antes del servicio. El bit 8 detecta repeticiones observadas por el software. Se requiere margen entre eventos para no perder muestras. Por ERR050144, TMR ascendente usa TCF al comparar 0xFFFF. El marcador precede al retorno a cero y por sí solo no extiende una marca de tiempo.

## Evidencia y límites por criterio

Referencia de registros y modos en el [manual i.MX RT1060 Rev. 3, capítulos 52–54](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf). Usar la [prueba del firmware](timer_test.py) para reproducir la evidencia sin placa.

| Criterio | Evidencia y trabajo abierto |
|---|---|
| 01 Registros | 249 direcciones, anchos, alineaciones y permisos contrastados con el SVD. PIT y GPT reconocen escribiendo uno, TMR escribiendo cero. Queda contrastar todos los efectos del silicio. |
| 02 Relojes | PIT usa PERCLK heredado. GPT usa IPG con divisor 1 y ambas compuertas. TMR usa IPG/1. Sin cambios de PLL. La pérdida de compuerta bloquea el acceso. Medir la frecuencia efectiva antes de convertir ticks a tiempo. |
| 03 Pines | Mux, pad, selección de entrada, recuperación al fallar y exclusión por canal o pin. 2 401 pares ordenados, incluidos los 49 conflictos consigo mismo. Pendiente la señal eléctrica. |
| 04 Ciclo de vida | Arranque con RAM contaminada, reserva simultánea de los 22 canales, cierre intercalado, restauración de prioridad, MCR, ENBL y pines. Se presupone propiedad exclusiva de los registros del canal y boot controlado. El cierre deja el contador detenido, sin reconstruir la programación previa. |
| 05 Operaciones | Periódico, disparo único, comparación, PWM y 36 combinaciones de captura. Se prueban límites, cancelación y claves caducadas. Se inyectan eventos, sin simular la evolución del reloj. |
| 06 IRQ | PIT 122, GPT 100 y 101, TMR 133–136. Los 84 subconjuntos por vector incluyen el vacío. Preservación de fuentes ajenas y rechazo de prioridad incompatible. El modelo llama a cada ISR directamente. Faltan preempción y latencia reales. |
| 07 DMA | Los modos de esta imagen trabajan sin buffers DMA. El catálogo detecta los 16 conflictos entre los cuatro perfiles PIT y las cuatro rutas del [diagnóstico DMA](DMA.md) que reservan el bloque completo. TMR rechaza DMA activo. Quedan la captura DMA de TMR y la ejecución integrada. |
| 08 Fallos | Límite de 1 024 lecturas de SWR en GPT, fallos de configuración y NVIC, reloj ausente y apagado fallido. Una avería persistente puede mantener una IRQ activa. El modelo presupone que cada acceso de bus termina. |
| 09 Contratos | Pruebas de Rattle y equivalencia simbólica indicadas abajo. El adaptador sigue siendo parte de la base de confianza. |
| 10 Emulación | HEX de 13 680 B, estado de 1 996 B y 232 B de pila observados en las sondas de arranque y perfiles. Falta acotar el peor anidamiento. SHA-256 en los resultados. |
| 11 Placa | Pendiente. Repetir el arranque en frío y verificar periodo, jitter, inversión, duty y captura con referencia externa. |
| 12 Rendimiento | Recuento de instrucciones y tamaños con control equivalente. Pendiente comparar tiempos, energía y dispersión frente a Teensyduino en placa. |

## Qué demuestra Rattle

Las seis [políticas totales](timer_policy.rt) especifican recarga, selección de flanco, intersección de banderas, acumulación, transición de disparo único y permiso de devolución. El [modelo de cinco transiciones](timer_model.rt) usa los contratos de la clave y de prioridad. Comprueba el armado por el titular, el filtrado de IRQ, el cierre con confirmación de reposo, la revocación y la conservación del evento al fallar la parada automática. El modelo recibe las observaciones del hardware como argumentos. La [prueba negativa](timer_proof.py) exige el rechazo de seis modificaciones deliberadas.

La [prueba de equivalencia](timer_equivalence.py) contrasta por separado el MIR y las instrucciones Thumb enlazadas de las seis políticas para todas las entradas u32. Z3 debe descartar diferencias y encontrar una si se cambia la resta de recarga. Se confía en el lector de MIR, Capstone, el intérprete del subconjunto usado y Z3. La prueba de tipos y teoremas usa el entorno Linux de Rattle. Quedan fuera el [adaptador MMIO](timers.s), la tabla generada, el orden físico de accesos, las carreras y el tiempo de respuesta. Se presupone un solo núcleo privilegiado, sin otro escritor por NMI, depurador o DMA. PRIMASK protege las secciones críticas frente a IRQ enmascarables.

## Reproducir y comparar

Preparar el [entorno de pruebas del proyecto](../README.md) con `bash prepare.sh proof` y binutils-arm-none-eabi 2.40. Desde esta carpeta ejecutar lo siguiente.

```sh
python3 -m pip install capstone==5.0.9 z3-solver==5.5.0.0
make timer-test timer-prove timer-equivalence timer-compare
cmp out/timers.json ../results/timers.json
cmp out/timer_compare.json ../results/timer_compare.json
```

El [control C++](timer_control.cpp) sustituye las seis decisiones manteniendo el mismo adaptador y gestor. Se toma el menor conteo de GCC ARM 15.2.1 con -O2, -O3 y -Os en cada caso. [Unicorn](timer_compare.py) cuenta las instrucciones Thumb de reserva, inicio, IRQ inyectada, consumo, parada y devolución. El rechazo evita la IRQ y el cierre del contador.

| Operación | Rattle | Mejor control |
|---|---:|---:|
| PIT | 904 | 906 |
| GPT | 1 085 | 1 087 |
| QuadTimer | 1 021 | 1 023 |
| PIT único | 918 | 920 |
| Captura TMR | 1 170 | 1 172 |
| PWM TMR | 1 187 | 1 189 |
| Periodo inválido | 500 | 500 |

En 2 817 muestras de funciones puras, la [especialización Thumb](timer_lower.py) ahorra una instrucción en las 256 acumulaciones y empata en el resto. Compartir el OR final reduce la función de 18 a 12 bytes. Aprovechar el acarreo de una negación reduce el permiso de devolución de 8 a 6 bytes. El comparador protege las ganancias. Las secuencias directas para intersección, límites y transición empatan con GCC. La primera usa dos AND y retorno. Las otras conservan las comprobaciones de rango y estado. Es un límite observado. Repetir si cambia el emisor o se integran las políticas en el llamador.

## Banco pendiente

El arranque de `out/timers.hex` prueba cada contador interno con 24 000 ticks y hasta 100 000 consultas. Mantiene las IRQ enmascaradas y termina en `timer_pass` o `timer_fail` sin señal de LED. Para el banco de pines preparar otra aplicación con interrupciones habilitadas y conectar por separado la salida 10 a la entrada 15 y la salida 41 a la entrada 12, con masa común y analizador de 3.3 V. Medir al menos 10 000 periodos, verificar flancos y probar capturas junto al límite del contador. Medir latencias con DWT y trazas externas, con y sin carga de IRQ, fijando reloj, caché y compilador para ambos controles. Comparar PIT con IntervalTimer y los demás modos con programación equivalente de registros. Quedan abiertos el encadenamiento PIT, otras fuentes y preescalas, las combinaciones de canales GPT y la integración con FlexPWM.
