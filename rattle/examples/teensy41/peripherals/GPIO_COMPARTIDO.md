# GPIO compartido en Teensy 4.1

[GPIO y criterios](GPIO.md) · [API de Rattle](gpio_api.rt) · [Ejemplo](gpio_demo.rt) · [Pruebas](gpio_shared_test.py) · [Resultados](../results/gpio_shared.json)

**Estado de IO01 e IO02A** — Prototipo probado en emulación. El [gestor común de recursos](RECURSOS.md) de la imagen controla los pines declarados, las compuertas y las interrupciones combinadas. Los vectores 80–87 dividen GPIO1–4 en mitades de 16 bits. El vector 157 reúne GPIO6–9.

## Uso

Cada cliente conserva un identificador devuelto por `gpio_claim`. El registro tiene una sola entrada por pin físico para las dos rutas. Una reserva vigente bloquea otra solicitud en cualquiera de los dos bancos. Las claves son únicas dentro de un arranque. Si el contador se agota, las nuevas reservas fallan hasta el siguiente arranque.

| Operación | Resultado |
|---|---|
| `gpio_claim(pin, fast, mode)` | Identificador distinto de cero o 0 al fallar. Banco normal con 0 y rápido con 1. Modos 0–6 de la [tabla GPIO](GPIO.md) |
| `gpio_get(pin, id)` | 0 o 1 para una entrada. 2 ante identificador, dirección o ruta inválidos |
| `gpio_put(pin, id, action)` | 0 baja, 1 alta y 2 invierte. Devuelve 1 al aceptar o 0 al rechazar |
| `gpio_listen(pin, id, trigger, priority)` | 1 al registrar una entrada y 0 al rechazar. Disparadores 0–4 de GPIO y prioridades codificadas 0, 16, …, 240 |
| `gpio_events(pin, id)` | Devuelve y vacía el contador del propietario. 0 sin eventos, 0xfffffffe en saturación y 0xffffffff ante clave o pin inválidos |
| `gpio_unlisten(pin, id)` | 1 al retirar la suscripción y descartar el conteo. 0 si no existe, se perdió la ruta o la clave es inválida |
| `gpio_release(pin, id)` | 1 al cerrar el pin, retirar la suscripción y devolver recursos. 0 si falla. Una clave anterior no permite usar una reserva posterior |

Ejemplo de un cliente Rattle para una entrada rápida con pull-up y ambos flancos. El llamador conserva el identificador y al terminar debe llamar a `gpio_release(2, id)`.

```rust
pub unsafe fn abrir_entrada() -> u32 {
    unsafe {
        let id = gpio_claim(2, 1, 1);
        if id == 0 { 0 }
        else if gpio_listen(2, id, 4, 128) == 1 { id }
        else {
            gpio_release(2, id);
            0
        }
    }
}
```

El [generador](gpio_shared.py) enlaza clientes con el mismo gestor y una tabla común. El diagnóstico reserva los pines 0, 2 y 13 al arrancar y deja disponible el 3. Para incluir otros pines se puede generar el ELF con `python3 gpio_shared.py --pins 0 2 3 13 14 --route 18:LPI2C1_SDA` tras preparar el índice. La ruta de otro protocolo reserva estáticamente el pad, la señal y el selector frente a los perfiles dinámicos. El generador no la inicializa. Incluir todas las rutas en el mismo plan. El programa de diagnóstico presupone 0, 2 y 13. Los pines 42–54 requieren autorización explícita por su uso compartido con microSD y memoria.

## Qué protege el gestor

- **Pin.** Comprueba la clave antes del acceso. Evita apropiarse de una salida o una fuente habilitada que detecta en el banco elegido o en su alias accesible. Al cerrar deja el pin como entrada sin excitación ni resistencias. La selección de banco se cambia al volver a abrir.
- **Reloj.** Guarda los campos CCM originales al adquirir la primera referencia. Restaura solo esos campos al liberar la última, conservando los bits vecinos. Si una compuerta no se activa, revierte las referencias adquiridas. Un cierre con ruta perdida conserva el propietario para reintentar tras recuperar el hardware.
- **Vector.** El primer suscriptor elige la prioridad. Se rechaza un vector ya habilitado, pendiente o con fuentes ajenas en su ámbito. Los demás usuarios deben coincidir en prioridad. Solo la última baja deshabilita la IRQ, limpia su pendiente NVIC y restaura la prioridad anterior.
- **Evento.** El manejador evalúa estado, máscara de habilitación, suscripciones y ámbito. Escribe unos únicamente en las banderas correspondientes. Procesa una instantánea por banco y entrega los conteos fuera de la interrupción. Un nivel sostenido queda enmascarado tras la primera entrega. Consumir los eventos, retirar la suscripción y volver a armar cuando desaparezca el nivel.
- **Concurrencia.** El [puente Thumb](gpio_manager.s) guarda y restaura PRIMASK en el Cortex-M7. El código de aplicación consume los eventos en contexto de hilo. No hay callbacks dentro de la sección crítica. La atención se limita a una pasada por los bancos asociados y una iteración por bit seleccionado.

Este contrato se aplica a clientes cooperativos de la misma imagen. Los identificadores son transferibles y predecibles. No hay aislamiento MPU. El código privilegiado que escriba registros, la API directa, NMI y DMA quedan fuera del arbitraje. La exclusión de rutas externas requiere un plan común. Las banderas pueden agrupar varios flancos del mismo pin antes del reconocimiento. Para contarlos a alta frecuencia hace falta un perfil de captura distinto.

## Evidencia reproducible

Desde esta carpeta y con el [entorno preparado](README.md) se ejecutan los siguientes comandos.

```sh
make gpio-shared-test
make verify
make gpio-irq-compare
cmp out/gpio_irq_compare.json ../results/gpio_irq_compare.json
```

La última comparación requiere el SDK de referencia de PJRC. El firmware se construye con Rattle y herramientas ARM. `out/gpio_shared.hex` es el diagnóstico. `out/gpio_all.elf` existe solo para emulación exhaustiva e incluye rutas reservadas.

1. Las [políticas GPIO](gpio_owner.rt) comprueban banco y modo, prioridad y selección de eventos. Las [políticas comunes](resource.rt) y su [modelo](resource_model.rt) cubren reservas y cierres. Todas pasan [theorem y typing](contracts.py). Una variante que autoriza una clave ajena falla en la segunda poscondición. La especialización del MIR de `gpio_hits` exige que la intersección incluya las cuatro entradas.
2. La prueba compara los 88 registros de los ocho bancos con el mapa del [manual NXP IMXRT1060RM, revisión 3, sección 12.6.1.1](https://www.pjrc.com/teensy/IMXRT1060RM_rev3_annotations.pdf#page=958). Revisa base, desplazamiento, acceso de 32 bits, permisos, campos e ISR de limpieza por escritura de uno.
3. Se ejecutan 110 rutas, 55 a la vez por configuración, 9 vectores, 2 048 operaciones intercaladas con semilla fija, cierres en orden mezclado, bloqueo por prioridad, agotamiento, saturación y eventos vecinos tardíos. Se comprueba la restauración de PRIMASK y de los campos compartidos.
4. El HEX coincide con su ELF y arranca con la RAM de gestión precargada con datos distintos de cero. El diagnóstico ocupa 31 392 B de imagen y 1 136 B de estado. En las llamadas de prueba se observaron hasta 448 B de la pila reservada de 1 024 B. Queda pendiente acotar la pila con excepciones anidadas.

Las pruebas de memoria y el modelo NVIC cubren efectos seleccionados. Las entradas a la excepción son sintéticas. El enlazador, el emisor ARM, el ensamblador, el modelo de hardware y la implementación completa del gestor permanecen fuera de las demostraciones formales.

## Rendimiento de la IRQ 157

[Comparador](gpio_irq_compare.py) y [resultados completos](../results/gpio_irq_compare.json). El [control C++](gpio_irq_control.cpp) implementa la misma entrega diferida, saturación, máscara de nivel, barreras y preservación de PRIMASK. Se toma el mejor resultado por fila de GCC ARM 15.2.1 con -O2, -O3 y -Os. El conteo incluye el cuerpo del manejador y su retorno. Se excluyen la entrada automática a excepción y el consumo en hilo.

| Caso | Gestor de Rattle y Thumb | Mejor control C++ |
|---|---:|---:|
| Sin suscripciones | 16 | 31 |
| Suscripción sin evento | 28 | 38 |
| Un evento | 45 | 60 |
| Dos eventos del mismo banco | 57 | 73 |
| Cinco eventos de cuatro bancos | 144 | 157 |
| Seis eventos con una fuente de nivel | 159 | 173 |
| 55 entradas simultáneas | 744 | 807 |
| Pila adicional observada | 16 B | 20 B |
| Texto y constantes locales de la IRQ | 140 B | 144 B |

El código inicial replicaba la entrega en cada banco y ocupaba 352 B. La versión actual comparte el procesamiento y conserva una comprobación corta por banco. Se eligió esa versión para mejorar también la ocupación de flash. El comparador rechaza la pérdida de cualquiera de las ventajas registradas. Estos resultados no miden ciclos ni establecen la latencia de la placa.

## Pendiente en placa

Probar el HEX de diagnóstico en una placa de laboratorio sin accesorios. La carga reemplaza la aplicación. Usar señales de 0–3.3 V en los pines 0 y 2 y tierra común. Con un solo generador verificar 1 000 ciclos de 100 Hz por entrada y 2 000 cambios del pin 13 en cada ensayo. El ejemplo invierte el LED según la paridad de la suma de eventos consumidos. Dos flancos en la misma lectura pueden dejarlo sin cambio. Para la prueba simultánea registrar cada contador por separado con instrumentación de banco.

Verificar la entrega del NVIC, la latencia máxima con interrupciones de mayor prioridad, la duración de las secciones con PRIMASK, reinicio en frío, integridad eléctrica, consumo y la revisión del silicio. Comparar también los costos del ciclo completo de reserva y cierre, aparte del despacho de IRQ. Mantener el perfil abierto hasta reunir esa evidencia.
