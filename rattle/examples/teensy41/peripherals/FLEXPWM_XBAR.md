# FlexPWM y XBAR en Teensy 4.1

**IO08 e IO12 · Prototipo del 26 de diciembre de 2026.** [Pruebas](../results/wave_report.json) · [Control C++](../results/wave_compare.json) · [Seguimiento](../PENDIENTES.md). Se ejecutó código Thumb en emulación. Ninguna salida de potencia está validada.

## Uso desde Rattle

El [diagnóstico](wave_client.rt) arranca PWM1.0 sin pin, genera un disparo VAL1 al terminar el periodo y consulta el detector 0 de XBARA1. El [adaptador](wave.c) espera como máximo 100 000 consultas con interrupciones enmascaradas. Los destinos de depuración son `wave_pass` y `wave_fail`. Una aplicación que use interrupciones debe habilitarlas tras configurar el sistema.

1. Reservar cada perfil con `resource_claim(p)`. Una clave cero indica rechazo. Los identificadores son locales a cada imagen.
2. Con todo el módulo detenido, llamar a `pwm_ack(p, key)` una vez para elegir fallas activas en alto, recuperación manual y sincronización al ciclo completo. La política persiste en el módulo. Verificar previamente que las señales de falla externas corresponden a esta polaridad. Si se detecta una entrada activa, corregirla antes de reintentar. El arranque exige los cuatro bits de protección de cada salida en DISMAP0.
3. Llamar a `pwm_start(p, key, config, high)` y después a `pwm_update` con la misma firma. El valor de config es `ticks | (dead << 17) | (div << 28)`. Validar cada campo antes de empaquetar. Los bits 0–16 indican de 2 a 65 536 ticks. Los bits 17–27 representan el tiempo muerto de cada transición, en ciclos de IPBus, de 1 a 2 047 para pares o cero para salida independiente. Los bits 28–30 eligen el divisor de IPBus de 1 a 128 como potencia de dos. El bit 31 queda en cero. Cada fase debe ser estrictamente mayor que dead. Es una cota conservadora si hay prescalador. El periodo nominal es ticks por el divisor dividido por la frecuencia IPBus. Las salidas estáticas de 0 y 100 % están excluidas.
4. Una actualización solo acepta cambios de periodo y ancho. Un LDOK pendiente bloquea otra actualización. El éxito significa que la programación se aceptó. La carga efectiva ocurre en el límite de ciclo. Un fallo de recarga o de lectura durante la actualización detiene el módulo gestionado. Las otras salidas del mismo módulo también se desconectan ante una falla compartida.
5. Con el productor activo, usar `xbar_connect(p, key, source, edge)`. Para una ruta simple, edge vale 0. Los detectores aceptan 1 en subida, 2 en bajada y 3 en ambos flancos. El selector 0 representa el reposo y se recupera mediante `xbar_stop`. Los selectores ocupados se rechazan. La ruta solo programa XBAR. El cliente debe reservar y configurar por separado los receptores como ADC_ETC, las funciones IOMUXC o la lógica AOI.
6. Consumir `pwm_events(p,key)` o `xbar_events(p,key)` por sondeo o después de una IRQ. En PWM, 0x1000 indica recarga, 0x2000 error de recarga, 0x4000 repetición sin consumir y 0x8000 parada por falla. El nibble bajo identifica FFLAG. XBAR devuelve 1 por flanco observado y 3 por repetición sin consumir. Las banderas pueden combinar eventos antes de atenderlos.
7. Detener primero los destinos con `xbar_stop`, luego el productor con `pwm_stop` y devolver cada clave con `resource_release`. Las operaciones de control devuelven 1 al completar y 0 si rechazan. Un 4 en inicio, actualización o cierre requiere conservar la clave y completar el cierre. Un 4 en ack indica que falta corregir la condición de falla. El cierre DMA puede devolver 3 por error de transferencia ya desconectada. Los datos resultantes se descartan.

Ejemplo de configuración para la imagen predeterminada. Reservar el perfil 201 para las salidas A y B de los pines 2 y 3. Con config igual a `1000 | (10 << 17)` y high igual a 250, el contador divide por uno y programa diez ciclos de separación en cada transición. Verificar las formas de onda sin cargas ni etapa de potencia antes de cualquier otro uso.

## Perfiles y propiedad

El [generador](wave_gen.py) reserva por submódulo, pad, selector, salida XBAR, canal eDMA y fuente DMAMUX. El contador, LDOK y la configuración de protección se comparten entre A, B y X de un mismo submódulo. Se permite un propietario por submódulo. Para dos salidas complementarias se usa un solo perfil. Dos destinos pueden escuchar una misma fuente. El contador conserva la reserva hasta desconectar el último destino. Los demás productores externos se gestionan fuera de esta imagen.

| Perfil | Función |
|---|---|
| 0–23 y 24–128 | XBARA1, destinos 0–23 y 26–130 respectivamente. Salidas 0–3 con IRQ opcional. El perfil 101 conecta ADC_ETC_TRIG00. |
| 129–144 y 145–160 | XBARB2 y XBARB3 hacia AOI1 y AOI2, entradas 0–15 de cada uno. |
| 161–176 | PWM interno. El índice u de 0 a 15 recorre PWM1 a PWM4 y SM0 a SM3 en ese orden. Su fuente en A es 40 + u y en B es 20 + u. |
| 177–195 | Salidas independientes en pines 0–9, 22–25, 28, 29, 33, 36 y 37 en ese orden. |
| 196–201 | Pares A/B predeterminados en 8/7, 4/33, 6/9, 36/37, 29/28 y 2/3. |
| 202–205 | Salidas XBARA1 0–3 con eDMA, en lugar de interrupción. |

En `wave_all.hex` los perfiles 196–203 habilitan los pines 42–47, 51 y 54. Los perfiles 204–206 son los pares 45/44, 43/42 y 47/46. Los seis pares anteriores pasan a 207–212 y los perfiles DMA a 213–216. **Usar esta variante únicamente con los pads de SD y memoria disponibles.** El diagnóstico de arranque permanece interno. Los archivos generados `out/wave.json` y `out/wave_all.json` contienen los planes PWM desde el índice 161.

Las fuentes válidas de XBARA1 están entre 1 y 87 salvo 30 y 31. XBARB2/3 aceptan 1 y 6–57 salvo 10 y 11. Los destinos 24, 25 y 131 de A están reservados. Los destinos 37 y 38 de A afectan simultáneamente a FAULT2 y FAULT3 de los cuatro módulos. El gestor impide cambiarlos con cualquier módulo activo y rechaza la realimentación de disparos PWM hacia fallas. El usuario debe excluir bucles combinacionales a través de periféricos externos.

## DMA con disparo por flanco

Los perfiles con DMA reservan en conjunto un detector, la solicitud 30, 31, 94 o 95 y el canal n de 0 a 3 correspondiente. Solicitar los dos buffers de 512 B con `dma_buffer(p,key,n,side)`, con side igual a 0 para origen y 1 para destino. La región empieza en 0x20250000 más 1 024 por canal, fuera de la RAM de estado. Conectar con un flanco distinto de cero. La solicitud se habilita después del descriptor y del DMAMUX. Cada evento mueve cuatro bytes y DREQ termina el bloque después de 128 solicitudes. Es una copia de memoria temporizada. La captura de registros PWM y las tablas de modulación por DMA siguen pendientes.

Consultar `dma_poll(p,key,n)` para distinguir ocupado (1), fin (2) y error (3). La CPU recupera los buffers tras cerrar la ruta. Se reutiliza el [motor eDMA](DMA.md), incluida la gestión de caché. El cierre desconecta DEN antes de drenar el canal. Una solicitud tardía mantiene la reserva. El diagnóstico inyecta flancos y transferencias en memoria simulada, sin medir arbitraje del bus ni verificar coherencia física.

## Demostraciones y base de confianza

Las siete [políticas totales](wave_policy.rt) cubren recarga, duración de fase, fuentes A y B, escritura enmascarada, filtrado de eventos y permiso de liberación. Las siete [transiciones y decisiones del modelo](wave_model.rt) cubren apertura, enlace, cierre, devolución, falla, elección de IRQ o DMA y devolución conjunta. La [prueba](wave_proof.py) exige theorem y typing de Rattle y el rechazo de nueve mutaciones. El modelo recibe observaciones como ready, quiet y el número de rutas pendientes. La exclusión y el estado físico que representan siguen siendo hipótesis del modelo.

La [comprobación simbólica](wave_equivalence.py) busca diferencias para todas las entradas u32 entre MIR y el Thumb enlazado de las siete políticas y de ocho funciones DMA en cada imagen. Comprueba también las dos mitades del selector, la conservación del campo vecino y que los bits W1C ajenos se escriban a cero. Para las tablas rápidas valida las instrucciones, alineación, salto y límites de la lectura y modela cada byte de flash como constante. Introducir un error en el módulo o en una tabla debe producir un contraejemplo.

Se confía en el entorno de pruebas de Rattle, el lector de MIR, Capstone, la semántica parcial implementada y Z3. El [adaptador C sin bibliotecas](wave.c), el ensamblador de recursos, los descriptores, el manejo físico de IRQ y la evolución del circuito se prueban por separado en emulación. Se supone un solo núcleo privilegiado, escrituras coordinadas, reset controlado, accesos de bus que terminan y ausencia de escritores en NMI o depuración. PRIMASK protege frente a interrupciones enmascarables.

## Criterios y evidencia

Manual [i.MX RT1060 Rev. 3](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf), tablas 4-3 y 4-5 a 4-10 y capítulos 55, 61 y 62. Revisar el [banco de emulación](wave_test.py) y los [doce criterios](../CRITERIOS.md).

| Criterio | Evidencia y límites |
|---|---|
| 01 Registros | 800 direcciones de 16 bits y permisos contrastados con SVD. Comprobación de campos SEL, W1C y comandos LDOK/CLDOK. |
| 02 Relojes | Compuertas CCM compartidas y pérdida de reloj inyectada. IPBus y divisores 1–128. Falta medir frecuencia efectiva. |
| 03 Pines | 27 rutas FlexPWM contrastadas con PJRC 1.62. Con las ocho de QuadTimer usadas por PJRC se alcanzan 35 pines distintos entre ambos diagnósticos. No se han activado juntos. |
| 04 Ciclo de vida | Arranque desde RAM contaminada, restauración de pads y prioridad, conflictos, claves caducadas y cierres parciales. Se conserva la política de fallas del módulo. |
| 05 Operaciones | 16 contadores, hasta nueve pares, 2 704 combinaciones de reserva PWM, 161 destinos XBAR y 64 rutas desde PWM, con actualización diferida y rechazo por LDOK. |
| 06 IRQ | 16 recargas, cuatro vectores de falla y dos vectores compartidos XBAR. Prioridad codificada 128. 24 patrones de flancos y pendientes. Se llaman las ISR directamente en el emulador. |
| 07 DMA | Cuatro solicitudes, transferencia de 512 B por fuente, inyección de error y drenaje tardío. Faltan las mediciones físicas y la carga de VAL por DMA. |
| 08 Fallos | Falla activa, reintento manual, pérdida de reloj, NVIC ocupado, error de recarga y escritura ignorada. Verificar desconexión y tiempos en placa. |
| 09 Contratos | Pruebas formales y límites descritos arriba. Falta demostrar la correspondencia entre el modelo y toda la secuencia MMIO. |
| 10 Emulación | 21 088 B de imagen y 2 844 B de estado por defecto. 272 B de pila observados en las sondas instrumentadas, sin cota de anidamiento. Hashes en resultados. |
| 11 Placa | Pendiente T09. Medir 10 000 periodos con analizador, tiempo muerto de ambas transiciones, supresión por falla y recuperación. Contrastar intervalos con referencia independiente y DWT con carga de IRQ y DMA. |
| 12 Rendimiento | Conteos y costo de flash disponibles. Faltan ciclos, dispersión, consumo y comparación directa de señal con Teensyduino. |

## Reproducción y rendimiento

Desde esta carpeta con el [entorno del proyecto](../README.md), binutils-arm-none-eabi 2.40 y GCC ARM 15.2.1. La compilación del adaptador usa solo GCC freestanding y el enlazador del proyecto. Se puede indicar WAVE_CC para usar un compilador externo. El control y la verificación de la tabla de pines requieren los archivos PJRC del entorno de referencia.

```sh
(cd .. && bash prepare.sh proof)
python3 -m pip install unicorn==2.1.4 pyelftools==0.33 capstone==5.0.9 z3-solver==5.5.0.0
make -j3 wave-verify
```

El [comparador](wave_compare.py) contrasta las decisiones con [C++ equivalente](wave_control.cpp) a -O2, -O3 y -Os usando el menor conteo por muestra. Se conserva el mismo adaptador compilado a -Os, cliente, gestor y motor DMA. Se cuentan instrucciones Thumb ejecutadas. Para PWM se incluyen reserva, reconocimiento de fallas, inicio, atención de recarga simulada, actualización y cierre. Las rutas XBAR simples incluyen reserva, conexión y cierre. El caso DMA mide armado y cancelación.

| Recorrido | Rápida | Compacta | Mejor C++ |
|---|---:|---:|---:|
| PWM interno | 1 790 | 1 790 | 1 794 |
| Par complementario | 2 140 | 2 140 | 2 144 |
| Ancho inválido | 605 | 605 | 607 |
| PWM hacia ADC_ETC | 2 553 | 2 554 | 2 558 |
| PWM y cancelación DMA | 3 409 | 3 410 | 3 414 |
| Detector de flancos | 987 | 988 | 988 |
| Ruta hacia AOI | 722 | 726 | 726 |
| Fuente reservada | 485 | 487 | 485 |

En 2 008 casos escalares la versión rápida mejora 403 y empata en los demás. Dos tablas de 88 y 58 bytes sustituyen las ramas de selección. Los símbolos de ambas decisiones pasan de 42 B en C++ a 178 B con tablas o 34 B en la compacta. La imagen completa compacta ahorra 144 B frente a la rápida. La compacta cuesta hasta dos instrucciones adicionales al rechazar ciertas fuentes. El emulador omite las esperas de flash. El resultado puede cambiar con caché y ejecución desde ITCM. El cálculo de recarga aprovecha el desplazamiento del resultado para validar el límite. Los filtros e inserciones ya usan dos operaciones lógicas y retorno. Repetir al cambiar el compilador o integrar funciones en el llamador.
