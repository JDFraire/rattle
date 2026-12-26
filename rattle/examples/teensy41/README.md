# Blink en Teensy 4.1 con Rattle y Teensyduino

[Seguimiento del proyecto](PENDIENTES.md) · [Auditoría de periféricos](PERIFERICOS.md) · [Criterios de cierre](CRITERIOS.md)

La [capa de periféricos en Rattle](peripherals/README.md) incluye los ejemplos independientes de Blink, UART, I²S y Ethernet nativo.

Para compilar sin Teensyduino, sigue la [ruta independiente para Cortex-M7](baremetal/README.md). Esta página documenta el control de referencia.

El LED integrado del pin 13 arranca apagado. La primera llamada a `loop()` que observa al menos 500 ms desde el último cambio invierte el nivel. Sin retrasos apreciables del bucle, el periodo esperado es 1 s y el ciclo útil 50 %. Si el bucle se retrasa, hace un solo cambio y reinicia la cuenta. No recupera flancos perdidos.

## Qué se ejecuta

- [src/lib.rt](src/lib.rt) decide si conservar o invertir el nivel. Sus dos poscondiciones abarcan cualquier `u32` y ambos valores booleanos. `#[total]` exige terminación y ausencia de pánico bajo las hipótesis de Rattle.
- `rattle mir` compila la función a MIR binario. [lower.py](lower.py) lee sus instrucciones, valida tipos y genera una función C++ inline. Se aceptan copias, comparaciones de u32, negación booleana, asignaciones, condicionales y un retorno. El formato y la firma son deliberadamente estrictos.
- [main.cpp](main.cpp) aporta la capa común. Teensyduino inicializa el chip, lee el reloj y controla GPIO7. La resta sin signo conserva los intervalos al cruzar el desbordamiento de `millis()`, siempre que no pase una vuelta completa entre observaciones.
- [reference.h](reference.h) es el control C++ escrito a mano. Las dos versiones comparten núcleo, enlazador, parámetros y optimización. Es una comparación con Blink no bloqueante, sin `delay()`.
- [prove.py](prove.py) ejecuta `theorem` y `typing` para la misma fuente. La prueba y la generación del MIR son invocaciones separadas. El traductor, GCC, el reloj, la inicialización y el acceso a GPIO quedan fuera de la prueba. Esta primera ruta experimental aún no es un backend ARM general ni un veredicto formal sobre el HEX.

## Reproducir en Linux x86-64 con AVX2

Desde esta carpeta, con Bash, GNU Make, curl, tar, zstd, sha256sum y Python 3.12. Usa una ruta sin espacios. Revisa [prepare.sh](prepare.sh) antes de ejecutarlo. Descarga el SDK PJRC 1.62.0 y una compilación comunitaria de [Rattle 3237c1496](https://github.com/oh-meh/rattle-unofficial-build) con hashes fijados. El modo de prueba usa también el [caché de lógica y contratos](https://github.com/suryarajendhran/rattle-builds) de esa revisión. Se confía en esas dependencias. No se reconstruyó el compilador del fork.

```sh
python3 -m venv /tmp/teensy41-venv
source /tmp/teensy41-venv/bin/activate
python3 -m pip install unicorn==2.1.4 pyelftools==0.33
bash prepare.sh proof
make -j6 test
make prove negative
make bench
```

Para generar solo los archivos HEX basta con `bash prepare.sh firmware` y `make -j6`. Este camino omite las pruebas. `make clean` borra solo `out/`. El archivo BUILD.bazel declara la biblioteca para la ruta de prueba del árbol de Open Rattle. Las mediciones aquí emplean la ruta directa del Makefile.

## Mediciones del prototipo

Arm GNU 15.2.1, Cortex-M7, Thumb-2, FPU FPv5-D16, 600 MHz configurados, USB Serial, -O2 sin LTO. Resultados de una sesión en una máquina virtual Linux. Las dos imágenes Intel HEX coinciden byte por byte.

| Medida | C++ | Rattle con puente C++ |
|---|---:|---:|
| Imagen de flash, con cabeceras y relleno | 21 504 B | 21 504 B |
| DTCM estática con alineación | 4 832 B | 4 832 B |
| RAM2 estática reservada | 12 416 B | 12 416 B |
| Banco ITCM reservado | 32 768 B | 32 768 B |
| Símbolo setup / loop | 40 / 68 B | 40 / 68 B |
| Reconstrucción de la aplicación, mediana | 493,611 ms | 514,360 ms |
| Comprobación adicional del contrato y tipos, mediana | — | 2 364,946 ms |

[bench.py](bench.py) reutiliza el núcleo, alterna el orden, omite el primer par y conserva diez tiempos por variante. La prueba se mide aparte, cinco veces tras un calentamiento, con lógica y contratos de core ya disponibles. Los tiempos de generación se solapan. El 4,2 % de diferencia entre medianas no establece una penalización estable. Las reservas de memoria son del enlazador y excluyen máximos de pila y heap. Véanse [tiempos](results/bench.json) y [pruebas](results/test.json).

**Qué se ganó.** Con `<=` en lugar de `<`, la función espera un milisegundo de más. Rattle rechazó la segunda poscondición. GCC aceptó la variante convencional y también detectó el defecto al añadir una prueba `constexpr` con `static_assert` para 500 ms. El contrato cuantifica sobre las entradas completas y la aserción probada cubre un caso concreto. Ninguna diferencia de rendimiento en la placa puede atribuirse al lenguaje en dos imágenes idénticas.

**Qué se ejecutó.** [test.py](test.py) carga las secciones ELF en Unicorn Cortex-M7 y llama a `setup` y a `loop` con un reloj simulado. Observa dirección, tamaño y valor de las escrituras GPIO. Cada variante pasó 20 009 iteraciones con 5 708 cambios, incluidos 20 cambios en los primeros 10 s simulados, saltos, ticks repetidos y desbordamiento. También altera un bit en cada byte del MIR y comprueba el rechazo. [negative.py](negative.py) comprueba que el traductor responde a cambios de operador y constante.

## Validación pendiente en placa

1. Usa un Teensy 4.1 de pruebas sin periféricos, con cable USB de datos. La carga sustituye el programa instalado. Evita equipos en servicio y placas bloqueadas que requieran EHEX.
2. Abre `out/rattle.hex` en [Teensy Loader](https://www.pjrc.com/teensy/loader.html), activa Auto y pulsa brevemente el botón Program. Confirma que se reinicia y parpadea el LED naranja. Para el control usa `out/cpp.hex`.
3. Si tienes analizador lógico, captura pin 13 respecto de GND durante al menos 60 s a 1 MS/s o más. Guarda la muestra inicial y cada transición, con encabezado `seconds,level` y valores 0/1. Repite con las mismas condiciones para el control.
4. Ejecuta `python3 capture.py rattle.csv` y `python3 capture.py cpp.csv`. El informe calcula periodo medio, frecuencia, ciclo útil, dispersión pico a pico del periodo y peor error frente a 1 s. Registra instrumento y frecuencia de muestreo. No se han medido tiempos físicos, consumo ni ciclos de CPU. La emulación comienza después del arranque y no representa la caché ni los periféricos eléctricos.
