# Auditoría de periféricos del Teensy 4.1

[Pendientes del proyecto](PENDIENTES.md) · [Ficha de cierre](CRITERIOS.md) · [Matriz de registros](results/coverage.csv)

El inventario inicial abarca **117 bloques** del i.MX RT1062. Incluye instancias repetidas, lógica interna y recursos de uso exclusivo de la placa. El [catálogo](peripherals/catalog.py) y las [pruebas](peripherals/test.py) cubren 6 473 registros, 12 057 funciones de acceso y 25 138 campos legibles. La cobertura física de cada driver sigue pendiente.

El [gestor común de recursos](peripherals/RECURSOS.md) admite los 117 bloques como claves. GPIO, LPUART6, ENET, SAI1, eDMA, PIT, GPT, QuadTimer, FlexPWM y XBAR lo usan en diagnósticos nativos. LPSPI4 y LPI2C1 tienen perfiles de reserva. El resto requiere declarar sus dependencias y verificar su integración antes de dar por cubierto el arbitraje.

## Cómo leer las tablas

| Estado | Evidencia mínima |
|---|---|
| Registros | Acceso de bajo nivel probado en memoria emulada. Falta demostrar la operación completa |
| Parcial | Existe una operación, configuración o integración limitada. Anotar el modo que falta |
| Prototipo | Hay una aplicación o diagnóstico concreto ejecutado en emulación |
| En placa | Hay mediciones físicas enlazadas. Quedan criterios por cerrar |
| Terminado | La ficha del modo y la instancia satisface los doce criterios |
| Bloqueado | Registrar el impedimento, la próxima acción y el último estado alcanzado |

Las tablas asignan cada bloque del CSV a una sola fila. Mantener los ID al actualizar y dividir una fila si divergen sus instancias. Añadir un enlace a la ficha correspondiente en la columna de evidencia. La última columna identifica la próxima prueba, no todos los requisitos de cierre.

## Pines, señales y temporización

| ID | Bloques NXP | Estado | Evidencia o alcance | Próxima prueba |
|---|---|---|---|---|
| IO01 | GPIO1, GPIO2, GPIO3, GPIO4 | Prototipo | [55 rutas normales](peripherals/GPIO.md). HEX con IRQ 86 en GPIO4 y LED en GPIO2 | [IRQ 80–87 emuladas](peripherals/GPIO_COMPARTIDO.md). Medir flancos y liberación en placa |
| IO02 | GPIO5, GPIO10 | Registros | Sin ruta asignada en el mapa digital de 55 pines | Verificar señales dedicadas y dominio de alimentación |
| IO02A | GPIO6, GPIO7, GPIO8, GPIO9 | Prototipo | [55 rutas rápidas](peripherals/GPIO.md). HEX con IRQ 157 en GPIO9 y LED en GPIO7 | Repetir [entrega compartida y cambio de banco](peripherals/GPIO_COMPARTIDO.md) en placa |
| IO03 | IOMUXC, IOMUXC_GPR | Parcial | 459 alternativas digitales e identificación de conflictos | Verificar selectores, niveles y pines compartidos con microSD y memoria |
| IO04 | IOMUXC_SNVS, IOMUXC_SNVS_GPR | Registros | Dominio de alimentación independiente | Confirmar funciones disponibles y retención durante reposo |
| IO05 | ADC1, ADC2 | Parcial | [Sondeo del resultado 0](peripherals/channels.py) | T05. Mapear las 18 entradas analógicas, calibrar y medir error, ruido y tasa |
| IO06 | ADC_ETC | Registros | Disparo de conversiones | Sincronizar ADC con PWM y DMA. Medir desfase y pérdidas |
| IO07 | CMP1, CMP2, CMP3, CMP4 | Registros | Comparadores analógicos | Probar umbral, histéresis y evento por cruce |
| IO08 | PWM1, PWM2, PWM3, PWM4 | Prototipo | [16 submódulos, 27 pines y hasta nueve pares](peripherals/FLEXPWM_XBAR.md) | T09. Medir frecuencia, ciclo útil, tiempo muerto y falla |
| IO09 | TMR1, TMR2, TMR3, TMR4 | Prototipo | [16 contadores, captura, comparación y PWM](peripherals/TIMERS.md) | T08. Medir flancos y marcador de límite por ERR050144 |
| IO10 | ENC1, ENC2, ENC3, ENC4 | Registros | Encoders en cuadratura | Generar A/B e índice. Comprobar sentido, posición y filtrado |
| IO11 | FLEXIO1, FLEXIO2, FLEXIO3 | Registros | Interfaces programables | Reservar temporizadores y desplazadores. Comprobar una transmisión y recepción |
| IO12 | XBARA1, XBARB2, XBARB3 | Prototipo | [161 destinos, disparos PWM, IRQ y eDMA](peripherals/FLEXPWM_XBAR.md) | T09. Medir disparos, latencia y sincronización con ADC_ETC |
| IO12A | AOI1, AOI2 | Registros | Lógica combinacional | Configurar tablas de verdad y comprobar rutas compartidas con XBARB2/3 |
| IO13 | GPT1 | Prototipo | [Blink](peripherals/blink_io.rt) y [alarma y comparación](peripherals/TIMERS.md) | T01 y T08. Verificar periodo, deriva, desbordamiento y reinicio |
| IO14 | GPT2, PIT | Prototipo | [Alarmas, captura GPT2 y arbitraje PIT](peripherals/TIMERS.md) | T08. Medir simultaneidad, cancelación y latencia de IRQ |

## Comunicaciones, almacenamiento y audio

| ID | Bloques NXP | Estado | Evidencia o alcance | Próxima prueba |
|---|---|---|---|---|
| COM01 | LPUART6 | Prototipo | [Eco en pines 0 y 1](peripherals/uart.rt) | T02. Medir errores de baudios, pérdida de datos y recuperación |
| COM02 | LPUART1, LPUART2, LPUART3, LPUART4, LPUART5, LPUART7, LPUART8 | Parcial | Envío si queda espacio | Completar RX, configuración independiente, FIFO y coexistencia con el reloj compartido |
| COM03 | LPSPI1, LPSPI2, LPSPI3, LPSPI4 | Parcial | Depósito de palabra en TX | T05. Documentar los tres puertos de placa y probar CS, RX/TX, modos 0–3 y DMA |
| COM04 | LPI2C1, LPI2C2, LPI2C3, LPI2C4 | Parcial | Comando de datos en TX | T05. Probar los tres buses de placa con START, reinicio repetido, STOP, NACK y recuperación |
| COM05 | CAN1, CAN2, CAN3 | Registros | CAN clásico y CAN FD donde corresponda | Con transceptores y terminación, probar filtros, arbitraje, errores y recuperación de bus-off |
| COM06 | USB1, USB2, USBNC1, USBNC2, USBPHY1, USBPHY2, USB_ANALOG | Registros | USB Device y Host pendientes | Separar roles. Probar enumeración, transferencias, desconexión y reconexión |
| COM07 | ENET | Prototipo | [Enlace PHY](peripherals/enet.rt) y [descriptores MAC](peripherals/frames.rt) por separado | T04. Validar RMII y MDIO, tramas RX/TX, errores y reconexión. Integrar después ARP, IP, ICMP, UDP y TCP |
| COM08 | ENET2 | Registros | Segunda instancia del chip | Determinar viabilidad de señales y PHY externo. No asumir un segundo conector |
| COM09 | USDHC1, USDHC2 | Parcial | Escritura de una palabra si el controlador ya está listo | Validar SDIO de 4 bits en el zócalo microSD, lectura, escritura, extracción y alcance de la otra instancia |
| AUD01 | SAI1 | Prototipo | [I²S dúplex con eDMA](peripherals/i2s.rt), PCM16 en ranuras de 32 bits | T03. Probar 44.1 y 48 kHz, continuidad, canales y recuperación. Añadir TDM y modo con reloj externo |
| AUD02 | SAI2, SAI3 | Parcial | Transmisión por sondeo en canal 0 | Confirmar qué señales salen de la placa. Completar el segundo puerto I²S/TDM y probar RX/TX |
| AUD03 | SPDIF | Registros | Audio digital S/PDIF | Medir sincronía, pérdida de señal y recuperación en RX/TX |

[Detalle de los diagnósticos](peripherals/README.md) · [Pruebas de Ethernet](peripherals/network_test.py) · [Resultados de I²S](results/audio.json)

El diagnóstico ENET utiliza el PHY de la versión con Ethernet y requiere el conector con magnéticos. El ejemplo de enlace no transmite paquetes. Los pines 42–47 se comparten con microSD y los 48–54 con las huellas de memoria. Las cantidades de puertos de placa y controladores del chip pueden diferir.

## Sistema, memoria y energía

| ID | Bloques NXP | Estado | Evidencia o alcance | Próxima prueba |
|---|---|---|---|---|
| SYS01 | DMA0, DMAMUX | Prototipo | [32 canales, siete rutas, doble buffer, caché, enlace, PIT e IRQ](peripherals/DMA.md). [Resultados](results/dma_stream.json) | T07. Validar transferencias en placa, caché activa, doble buffer e IRQ de error |
| SYS02 | CCM, CCM_ANALOG, XTALOSC24M | Parcial | Compuertas, GPT1 y perfiles de PLL para audio y red | Medir frecuencias, rechazo de perfiles incompatibles y pérdida de bloqueo |
| SYS03 | NVIC, SystemControl, CM7_MCM | Parcial | [Arranque y vectores](baremetal/board.s). El [gestor de GPIO](peripherals/GPIO_COMPARTIDO.md) arbitra nueve vectores y conserva prioridades | T06. Añadir SysTick, PendSV, prioridades, excepciones, HardFault y diagnóstico |
| SYS04 | MPU, FLEXRAM | Registros | Protección y partición de memoria | Probar límites ITCM/DTCM/OCRAM, protección de pila y cachés de datos e instrucciones |
| SYS05 | FLEXSPI | Parcial | Cabecera de flash y ejecución desde memoria externa | Probar arranque físico y operaciones seguras sin modificar la imagen en ejecución |
| SYS06 | FLEXSPI2 | Registros | Memoria QSPI opcional | Detectar PSRAM y flash instaladas. Probar límites, lectura y escritura en área de pruebas |
| SYS07 | SEMC | Registros | Interfaz de memoria externa | Determinar viabilidad de conexión y comprobar temporización si es accesible |
| SYS08 | SNVS | Registros | RTC y dominio respaldado | Validar fecha, alarma, deriva y retención con batería |
| SYS09 | WDOG1, WDOG2, RTWDOG, EWM | Registros | Watchdogs y monitor externo | Verificar servicio, vencimiento controlado y causa de reinicio |
| SYS10 | GPC, PGC, PMU, DCDC, SRC | Registros | Energía y reinicio | Medir consumo, despertar, retención y restauración de relojes |
| SYS11 | TEMPMON | Registros | Temperatura interna | Comprobar calibración, lectura y alarma con referencia |
| SYS12 | TRNG, DCP, BEE | Registros | Aleatoriedad y aceleradores internos | Validar disponibilidad, estados, errores y compatibilidad con vectores de prueba publicados |
| SYS13 | AIPSTZ1, AIPSTZ2, AIPSTZ3, AIPSTZ4, CSU | Registros | Permisos y buses internos | Documentar permisos y comprobar aislamiento en emulación |
| SYS14 | OCOTP, ROMC | Registros | Configuración permanente y ROM | Documentar interfaz y lecturas permitidas. Excluir escrituras irreversibles de las pruebas |
| SYS15 | CSI, LCDIF, PXP | Registros | Cámara, pantalla y procesador de píxeles | Revisar rutas físicas y memoria necesaria. Probar patrones de imagen por controlador |
| SYS16 | KPP, TSC | Registros | Teclado matricial y controlador táctil | Confirmar accesibilidad de señales y referencias de prueba por variante |

## Funciones que atraviesan varios bloques

Estas tareas tienen seguimiento propio sin sumar instancias al inventario NXP.

- [ ] F01. Interrupciones externas, captura de pulsos y comparación de salida. Coordinar GPIO, GPT, QuadTimer y NVIC.
- [ ] F02. Audio MQS y adquisición por ADC. Verificar sus rutas, reloj y calidad de señal. Probar el códec SGTL5000 por I²C aparte del puente digital I²S.
- [ ] F03. EEPROM emulada. Delimitar la región de flash y verificar persistencia, desgaste y recuperación ante un corte de energía.
- [ ] F04. Validar FPU y DSP desde el backend. Comprobar preservación del contexto, precisión y ciclos.
- [ ] F05. Probar el perfil conjunto de audio, Ethernet nativo y microSD. Registrar saturación, pérdida de tramas y márgenes de tiempo de los buffers.
- [ ] F06. Mantener una tabla de rutas por placa con los recursos exclusivos, alternativos y físicamente inaccesibles. Identificar cada variante sin PHY, sin memoria opcional o con restricciones de arranque.

Referencias para revisar la exposición física de señales y los registros en la [ficha de PJRC](https://www.pjrc.com/store/teensy41.html), el [manual del i.MX RT1060](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf) y el [SVD de NXP utilizado](https://github.com/nxp-mcuxpresso/mcux-soc-svd/tree/a7d2076d9942a57f23e5e163596b2796ed61eeb5/MIMXRT1062).
