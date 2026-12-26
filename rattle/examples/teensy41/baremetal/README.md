# Blink directo para Teensy 4.1

[Seguimiento del proyecto](../PENDIENTES.md) · [Auditoría de periféricos](../PERIFERICOS.md) · [Criterios de cierre](../CRITERIOS.md)

Esta variante genera un HEX para una placa estándar desbloqueada con i.MX RT1062. Solo necesita el compilador Rattle, Python, Make y GNU Binutils para Arm. No compila C ni C++, no enlaza bibliotecas de Arduino o PJRC y no requiere instalar Teensyduino. Se conserva el cargador físico de la placa.

## Compilar en Linux x86-64 con AVX2

Desde esta carpeta, instala el paquete de tu distribución `binutils-arm-none-eabi` (probado con 2.40), Bash, curl, tar, Make y Python 3.12. Revisa [prepare.sh](../prepare.sh) antes de descargar las dependencias. El modo `bare` usa la compilación comunitaria de Rattle 3237c1496 con SHA-256 fijado. También se puede proporcionar un directorio RATTLE_HOME compatible con bin/rattle y lib/core.rt{c,i}.

```sh
(cd .. && bash prepare.sh bare)
make -j4
arm-none-eabi-objdump -d out/blink.elf
```

El resultado está en `out/blink.hex`. Para repetir las pruebas de máquina y las de la función pura, desde esta misma carpeta ejecuta lo siguiente.

```sh
python3 -m venv /tmp/t41-bare
source /tmp/t41-bare/bin/activate
python3 -m pip install unicorn==2.1.4 pyelftools==0.33
make test negative
(cd .. && bash prepare.sh bare-proof && make prove)
(cd .. && RATTLE_HOME="$PWD/.sdk/rattle" LOGIC_SRC="$PWD/.sdk/upstream" CHECKED="$PWD/.sdk/proofs" python3 prove.py --negative)
```

## Recorrido de una decisión

1. [lib.rt](../src/lib.rt) fija el umbral de 500 ms mediante dos poscondiciones. Rattle genera MIR. [thumb.py](thumb.py) reutiliza solo el lector binario de [lower.py](../lower.py) y emite ensamblador Thumb-2. Acepta la firma de Blink, dos locales booleanos, comparaciones sin signo contra literales, copia, negación y bifurcaciones. Rechaza las formas que no admite. Es un prototipo limitado a esta interfaz.
2. [flash.ld](flash.ld) coloca el bloque FlexSPI al inicio de la flash, el IVT de la ROM a 0x1000 y los vectores de excepciones a 0x1400. La imagen se ejecuta desde flash. Se reservan 1024 bytes de pila en OCRAM fija. El enlace rechaza datos mutables porque el arranque aún no inicializa .data ni .bss.
3. [board.s](board.s) instala MSP y VTOR, habilita los relojes necesarios y configura GPIO2_IO03 en el pin 13. GPT1 cuenta milisegundos mediante el cristal de 24 MHz dividido entre 12 y 2000. El bucle consulta el contador con interrupciones enmascaradas y resta módulo 2^32. Se requiere al menos una observación por vuelta completa. La función recibe tiempo y estado en r0 y r1. La salida en r0 determina las escrituras SET y CLEAR.
4. No se cambia la frecuencia de CPU que dejó la ROM. Tampoco se inicializan PLL, cachés, USB, gestor de memoria ni planificador. Una excepción no recuperable detiene la ejecución en un lazo. No hay suspensión entre lecturas. Es una base de laboratorio.

## Resultados y límites

| Imagen | Flash con relleno | DTCM y RAM2 estáticas sin pila | Cambios en 20 009 consultas |
|---|---:|---:|---:|
| [Teensyduino con USB Serial](../results/test.json) | 21 504 B | 17 248 B | 5 708 |
| [Teensyduino adaptado sin USB](../results/no-usb.json) | 16 384 B | 3 232 B | 5 708 |
| [Rattle directo con arranque propio](../results/baremetal.json) | 6 080 B | 0 B | 5 708 |

La reducción de imagen es del 71.7 % y 62.9 % respectivamente. Los 6 080 bytes incluyen 5 824 bytes previos a la primera instrucción, incluidos huecos, vectores y cabeceras. La función generada ocupa 30 bytes. El estado vive en registros. Las cifras de RAM excluyen la pila y la reserva de ITCM de 32 KiB de los controles. No representan toda la memoria disponible. La diferencia incluye las decisiones de arranque, el enlazador y los servicios que se omitieron. No permite inferir velocidad, consumo ni una ventaja intrínseca del lenguaje.

El control sin USB es experimental. En Teensyduino 1.62 la opción USB_DISABLED está comentada y el núcleo sin cambios no enlaza con ella. [compare.sh](compare.sh) prepara una copia temporal, declara serialEvent como símbolo débil y añade un usb_isr vacío para la ruta de fallo. Solo para reproducir ese control se necesita el SDK antiguo. Desde esta carpeta usa `(cd .. && bash prepare.sh firmware)` y después `bash compare.sh`. La compilación independiente nunca invoca este control.

[test.py](test.py) valida las sumas Intel HEX, compara la imagen con el ELF, revisa los campos de arranque y ejecuta desde la entrada IVT en Unicorn. Modela el fin del reset de GPT y suministra lecturas de contador. Comprueba cada escritura, los bits vecinos y el cruce por cero. [negative.py](negative.py) recompila una mutación de la comparación y comprueba que retrasa el primer flanco a 501 ms. Los contratos de Rattle se comprueban por separado sobre la función fuente. Estos ensayos no prueban formalmente el emisor, la ROM, FlexSPI ni los periféricos.

## Pendiente en placa

Conserva el programa original. Usa una Teensy 4.1 de pruebas sin periféricos, con cable USB de datos. No uses este HEX en una placa bloqueada. Abre el HEX en [Teensy Loader](https://www.pjrc.com/teensy/loader.html), activa Auto y pulsa brevemente Program. La carga reemplaza la aplicación. No habrá puerto serie USB. Para volver a programar usa el botón. Comprueba también el arranque tras desconectar y reconectar la alimentación.

El LED debería alternar cada 500 ms. Para medirlo, captura pin 13 respecto a GND durante 60 s y exporta el nivel inicial y cada flanco con columnas `seconds,level`. Ejecuta `python3 ../capture.py captura.csv`. El periodo esperado es 1 s, con ciclo útil del 50 %. Aún falta medir arranque, periodo, dispersión y consumo reales.

Referencias de hardware y formato de arranque en el [manual NXP RT1060](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf), la [placa PJRC](https://www.pjrc.com/store/teensy41.html) y los [parámetros FlexSPI de referencia](https://github.com/PaulStoffregen/cores/blob/master/teensy4/bootdata.c).
