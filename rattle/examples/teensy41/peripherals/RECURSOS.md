# Propiedad de recursos en Teensy 4.1

[Seguimiento](../PENDIENTES.md) · [Perfiles](resources.py) · [Interfaz](gpio_api.rt) · [Contratos](resource.rt) · [Modelo](resource_model.rt) · [Pruebas](resources_test.py) · [Resultados](../results/resources.json)

## Qué garantiza la reserva

Un perfil describe los recursos que necesita un controlador durante toda una operación. La aplicación solicita el conjunto completo. Si UART ya ocupa el pin 0, fracasa tanto la reserva de GPIO1 como la de GPIO6 para ese pin. Si otro controlador tiene DMA 1, la solicitud de I²S falla antes de habilitar los relojes o tomar DMA 0.

El [generador](resources.py) acepta los 117 nombres del catálogo SVD y los nombres de compuertas del catálogo CCM. Construye una lista de conflictos por perfil. Dos perfiles chocan cuando uno reclama en exclusiva una clave que el otro reclama o utiliza. Por ejemplo, dos canales distintos utilizan DMA0 y DMAMUX como recursos comunes. Una solicitud exclusiva de DMA0 bloquea ambos. La lista es simétrica. Los perfiles estáticos evitan asignaciones dinámicas y reservas parciales entre llamadas.

| Función | Contrato del cliente |
|---|---|
| `resource_claim(profile)` | Devuelve una clave nueva o 0. Reserva el conjunto y habilita sus compuertas. El controlador configura sus registros después |
| `resource_valid(profile, ticket)` | Devuelve 1 solo para la reserva vigente. Es una consulta puntual. El cliente debe sincronizar sus propias tareas si transfiere la clave |
| `resource_release(profile, ticket)` | Devuelve 1 al liberar. Exige haber detenido el dispositivo y sus IRQ y DMA. Ante fallo al detenerlo se conserva la reserva para reintentar |
| [API GPIO](GPIO_COMPARTIDO.md) | Comparte el contador de claves, las compuertas y el control de conflictos. Además abre y cierra el pin y gestiona las IRQ combinadas |

Los identificadores son índices locales de la imagen, publicados como símbolos `PROFILE_nombre`. Una clave de GPIO se presenta con su pin a la API GPIO. El resto de los perfiles se gestionan con su índice. Los números de reserva crecen hasta 0xffffffff y se agotan hasta el siguiente arranque. El cliente debe descartar todas las claves al reiniciar.

En las [imágenes con eDMA](DMA.md) el puente rechaza explícitamente la devolución si aún hay canales en uso o suscripciones de finalización. La llamada de parada comprueba el estado del canal antes de devolver el buffer.

## Perfiles de placa

| Índice en la imagen compartida | Perfil | Recursos principales |
|---|---|---|
| 0 | UART | LPUART6, pines 0 y 1 y raíz común UART |
| 1 | I²S | SAI1, pines 7, 8, 20, 21 y 23, PLL4, raíz SAI1 y eDMA 0 y 1 |
| 2 | Ethernet | ENET, PLL de red, GPIO2 compartido y doce pads dedicados al PHY |
| 3 | SPI | LPSPI4, pines 10–13 y raíz LPSPI |
| 4 | I²C | LPI2C1, pines 18 y 19 y raíz LPI2C |

Los diagnósticos independientes de UART, I²S y Ethernet enlazan solo su propio perfil en el índice 0. Reservan antes de entrar en el driver y mantienen la clave hasta el reinicio, incluso en su estado de error. El diagnóstico I²S añade el LED y el de Ethernet incorpora el LED y GPT1. SPI e I²C tienen pruebas de reserva y siguen pendientes sus transacciones completas. Los ejemplos directos de Blink y las dos imágenes de comparación GPIO siguen siendo controles aislados.

### Añadir otro controlador

Declarar un `Profile` en el plan de la imagen. Usar `blocks` para instancias exclusivas, `uses` para bloques subdivididos, `routes` para señales del catálogo, `pads` para pads físicos adicionales y `clocks` para compuertas. Añadir canales `dma`, vectores exclusivos `irq` y raíces `roots` según el driver. Registrar cualquier raíz nueva en el vocabulario del generador. Enumerar todas las dependencias del controlador y probar cada conflicto en ambos órdenes. Por ejemplo, una alternativa que ocupa el segundo canal de audio puede declararse con esta línea.

```python
Profile('adc_dma', ('ADC1',), ('adc1',), dma=(1,))
```

Esta declaración reserva recursos. El driver sigue a cargo del encaminamiento de disparos, la petición DMAMUX, los buffers y la configuración eléctrica. En la imagen compartida, los vectores 80–87 y 157 pertenecen al [árbitro de GPIO](gpio_manager.s). Las demás reservas de IRQ son exclusivas y por sí solas no instalan un manejador. Una ruta externa de `gpio_shared.py --route` bloquea los perfiles con señal, pad o selector coincidente. Las conexiones a SD y memoria requieren autorización expresa.

## Implementación y prueba formal

El [puente Thumb](resources.s) guarda PRIMASK y lo restaura en todas las salidas públicas. Recorre como máximo la lista de conflictos del perfil y sus compuertas. El primer usuario guarda los campos CCM y el último los restaura sin alterar vecinos. Si una compuerta falla se deshace el prefijo adquirido en orden inverso. El dueño y el contador global se publican después del éxito. No hay esperas activas por otro propietario. El tiempo con interrupciones enmascaradas depende del plan.

Las siete funciones totales de [resource.rt](resource.rt) se compilan en el firmware. El [modelo de referencia](resource_model.rt) se comprueba junto con ellas y con las [políticas GPIO](gpio_owner.rt) mediante `theorem` y `typing`. Las doce funciones del modelo describen transiciones y escenarios de composición. No se agregaron axiomas.

| Propiedad | Alcance de la demostración |
|---|---|
| Reserva | Para una tabla arbitraria, solo cambia la entrada libre solicitada. Una aceptación incrementa el contador sin desbordarlo. Una denegación conserva toda la tabla y el contador |
| Conflictos | El [invariante](proofs/Invariants.antt) exige que cada índice ya recorrido apunte a un dueño libre. La longitud restante decrece. Un índice fuera de rango bloquea la operación. Dos solicitudes incompatibles desde el estado vacío no pueden conservar dos propietarios |
| Cierre y reutilización | El modelo conserva la tabla ante una clave ajena o un cierre fallido. Una reserva nueva rechaza la clave anterior del mismo arranque |
| Compuertas | Para cualquier posición de una lista sin duplicados, el fallo de la secuencia o de la preparación conserva su número de usuarios |
| IRQ GPIO | Se modelan autorización, primera y última suscripción, prioridad, recuento y descarte de eventos al cerrar. La selección de banderas observa estado, habilitación, suscripciones y ámbito |

La demostración presupone que el plan describe fielmente los conflictos y que la tabla inicial y las listas de compuertas son válidas. La correspondencia entre las listas de índices del modelo y los punteros emitidos, el código de las secciones críticas, la compilación de MIR, los registros y las excepciones aún requieren una demostración de extremo a extremo. El cliente declara que el controlador está detenido al llamar a la liberación general. El gestor no comprueba el estado físico de cada DMA.

La exclusión rige para clientes cooperativos en el mismo núcleo. Las claves son transferibles. No hay aislamiento por MPU. El acceso directo privilegiado, las NMI, los maestros de bus y los drivers con recursos omitidos en su declaración pueden eludirla. La tabla de 117 bloques comprueba la admisión de nombres. Cada driver requiere su propio perfil y pruebas.

## Reproducción y costo

Con el [entorno preparado](README.md), ejecutar `make verify`. Para repetir solo la prueba de conflictos con las imágenes construidas, ejecutar `python3 resources_test.py`. Las [pruebas negativas](contracts.py) deben rechazar una clave ajena, la aceptación de un conflicto, saltarse un propietario, publicar un fallo, perder una referencia y modificar el contador al denegar.

En emulación se comprueban 14 perfiles, incluidos nueve de prueba. Las 196 parejas ordenadas contienen 42 rechazos. También se comprueban 324 conflictos con pines, 4 096 operaciones mixtas y fallos con datos previos en RAM. El diagnóstico de GPIO conserva sus propias pruebas de 110 rutas. Las pruebas de arranque detienen la CPU antes del primer acceso del driver y verifican éxito o fallo de la reserva.

| Imagen | Bytes antes | Bytes ahora | Estado del gestor |
|---|---:|---:|---:|
| GPIO compartido | 30 160 | 31 392 | 1 136 B |
| UART | 7 088 | 8 160 | 24 B |
| Ethernet | 9 440 | 10 528 | 48 B |
| I²S a ambas frecuencias | 10 976 | 12 416 | 44 B |

La referencia es la [revisión anterior](https://github.com/JDFraire/rattle/commit/0a9ec83f5ccb6408ae772e791cb05bedbaa9e5fa). El estado de GPIO subió 76 B. La [comparación del cuerpo de IRQ 157](../results/gpio_irq_compare.json) se conserva. Quedan abiertos el costo de adquisición y cierre frente a un control equivalente, los ciclos reales y las cotas con preempción.
