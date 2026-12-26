# Cuándo considerar terminado un periférico

[Seguimiento](PENDIENTES.md) · [Auditoría por bloque](PERIFERICOS.md)

El cierre corresponde a **una instancia, un modo y una variante de placa**. Validar SAI1 como maestro estéreo a 48 kHz no cubre SAI2, TDM ni otro perfil de reloj. La cobertura de registros, un HEX generado y una prueba en emulación son evidencias parciales.

## Regla de cierre propuesta

Una ficha se cierra cuando los doce puntos tienen evidencia reproducible o una justificación concreta de por qué alguno no aplica. Un criterio pendiente, bloqueado o con fallo impide el cierre. Si la placa carece de una ruta física, registrar la limitación sin atribuirle una validación. Los bloques internos se prueban a través de un efecto observable en la placa.

Definir el contrato antes de implementar la operación. El punto 9 reúne los resultados. Una prueba de una función pura solo respalda esa función. Identificar siempre los supuestos sobre el emisor ARM, el ensamblador y el hardware. La emulación y la validación física se registran por separado.

## Rendimiento exigido para el cierre

**La paridad con Teensyduino es el mínimo.** Comparar cada operación y modo con el mejor control equivalente medido. Para una función sin equivalente directo, documentar el control C/C++ y las diferencias. Separar el acceso directo de la API con validaciones. Mantener contratos, errores, orden de accesos, barreras y condiciones de concurrencia.

1. Antes de medir, fijar carga, datos, compiladores, opciones, placa, reloj, caché y condiciones de interrupción. Elegir métricas, sentido de mejora y método para resolver incertidumbre. Incluir rutas de fallo y casos límite.
2. Si una métrica requerida queda por debajo del control, mantener abierto el punto 12. Aislar la causa, optimizar y repetir la comparación. Registrar por separado los costos si las garantías difieren.
3. Si se alcanza la paridad, ensayar una mejora y buscar regresiones en el resto de las métricas. Conservar como prueba de regresión cada ganancia reproducible. La dispersión de los tiempos puede dejar una comparación inconclusa.
4. Cuando se agoten las alternativas razonables, documentar el límite de esa métrica. Incluir la restricción, intentos, datos, costo y qué cambio justificaría volver a intentarlo. Distinguir una cota demostrada de un límite observado. La falta de placa o de mediciones deja la validación abierta.

Para aceptar el criterio se requiere paridad o mejora en las métricas acordadas, junto con evidencia de la búsqueda de mejoras en los empates. Un menor número de instrucciones en emulación solo acredita ese conteo. Los tiempos, consumo y dispersión se comprueban en placa.

## Ficha reutilizable

Copiar esta sección a un archivo junto al driver. Sustituir los campos entre corchetes y añadir la evidencia junto a cada casilla. Si un punto no aplica, escribir **N/A**, explicar la razón y conservar el número del criterio.

**[ID de auditoría] · [instancia] · [modo] · [placa y revisión]**

| Campo | Completar |
|---|---|
| Estado, responsable y fecha | [Estado actual, persona si está asignada, fecha] |
| Alcance y exclusiones | [Operaciones, tasas, límites, dependencias y hardware externo] |
| Reproducción | [Commit, compilador, comando, hash del firmware y configuración] |
| Garantías y supuestos | [Propiedades demostradas, código de confianza y riesgos abiertos] |
| Banco | [Conexiones, instrumentos, entradas de prueba y condiciones] |
| Rendimiento | [Operación y control, condiciones, métricas, datos originales, cambios y regresiones] |
| Límite o mejora | [Alternativas probadas, resultado, costo, justificación del empate y condición para reabrir] |
| Próxima acción | [Prueba concreta, resultado esperado y bloqueo si existe] |

- [ ] **01. Registros.** Contrastar dirección, ancho, alineación, permisos, campos reservados y efectos de lectura o escritura con el manual. Probar accesos inválidos en simulación.
- [ ] **02. Relojes.** Especificar fuente, compuertas, divisores y tolerancias. Comprobar la frecuencia y el comportamiento si falta el reloj o el PLL no se estabiliza.
- [ ] **03. Pines.** Validar ruta, mux, selector de entrada y configuración eléctrica. Rechazar conflictos de pin y documentar conexiones dedicadas y componentes externos.
- [ ] **04. Inicialización y cierre.** Probar arranque en frío, reinicialización, fallo parcial, apagado y liberación de pines, relojes, IRQ y buffers sin alterar otros usuarios.
- [ ] **05. Operaciones.** Cubrir los modos bloqueantes y no bloqueantes aplicables. Probar límites, estado ocupado, cancelación y orden de datos.
- [ ] **06. Interrupciones.** Verificar vectores, prioridades, reconocimiento de eventos, concurrencia y latencia. Confirmar que no queden interrupciones activas al cerrar.
- [ ] **07. DMA.** Comprobar petición, canal, alineación, tamaño, propiedad CPU–DMA, coherencia de caché y recuperación por error. Probar límites y ausencia de escrituras fuera de rango.
- [ ] **08. Errores y tiempos límite.** Establecer esperas acotadas, errores observables y ruta de recuperación. Inyectar desconexión, saturación o pérdida de reloj según corresponda.
- [ ] **09. Contratos de Rattle.** Enlazar precondiciones, poscondiciones, invariantes y terminación aplicables. Guardar los resultados de theorem y typing y una prueba negativa que falle por la propiedad esperada. Declarar cualquier operación sin demostrar.
- [ ] **10. Emulación.** Ejecutar el objeto o HEX correcto. Contrastar la secuencia de accesos y los resultados en casos normales, de frontera y de fallo. Documentar qué respuestas se inyectan.
- [ ] **11. Hardware físico.** Repetir en la placa indicada con capturas. Probar reinicio, carga sostenida, errores y coexistencia con otros usuarios de los recursos. Comparar con tolerancias fijadas de antemano.
- [ ] **12. Benchmark.** Aplicar la [regla de rendimiento](#rendimiento-exigido-para-el-cierre) y adjuntar la comparación reproducible. Adjuntar datos de memoria, rendimiento, latencia, dispersión y consumo según el caso.

**Decisión final** — [Abierto, bloqueado o terminado]. [Revisión, fecha, enlaces a resultados y criterios que requieren repetir pruebas].

## Ejemplo de lectura de la evidencia

En [SAI1](peripherals/i2s.rt), los [contratos de audio](peripherals/audio_policy.rt) cubren la selección de parámetros, el patrón estéreo y máscaras de error. La [prueba de audio](peripherals/audio_test.py) inyecta datos de recepción y comprueba descriptores. El punto 11 sigue pendiente hasta medir los relojes y recibir datos reales en la placa. El punto 12 necesita un control comparable. El estado sigue siendo **prototipo**.
