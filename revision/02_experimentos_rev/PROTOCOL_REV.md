# Protocolo de revisión (robotics-4719055): estudios exploratorios adicionales

Fijado y con hash (`freeze_rev.json`) antes de medir. Todos los estudios de este protocolo son
**exploratorios**: responden a preguntas de los revisores y no sustituyen ni modifican los resultados
confirmatorios de E1a–E3, cuyo protocolo (`experiments/ros2_studies/PROTOCOL.md`) no se toca.
Antes de congelar solo se hizo una prueba de humo de 2 intentos por tarea, fuera de `results/`, que no se analiza.

## Común (idéntico a E1–E3 salvo lo indicado)
- ROS 2 Humble, `rclpy`, Fast DDS por defecto, solo localhost, Best-Effort, profundidad 5, fuente a 20 Hz.
- SIGKILL con tiempo exponencial (media 60 s), reinicio tras exponencial (media 4 s), rastreador lógico con 1.65 s.
- Primer paso hasta 0.5 s sin señal; 2 s de señal estable antes de cada intento. Máximo seis tareas a la vez,
  más la calibración continua de L en otro dominio (que ahora se reinicia sola si se bloquea; ver D1 original).
- Semillas 7000 + índice de tarea. Bootstrap de 10 000 remuestreos. n no se cambia según resultados.
- Predicciones congeladas con L = 1.661 s (E1a), en `predicciones_congeladas.txt`. Se informa además la
  predicción con la L medida en este estudio.
- Se registra, al inicio de cada intento, memoria disponible, swap libre y carga del host.
- El host es el mismo de E1–E3 (AMD Ryzen 5 3400G, 8 hilos, 15 GB RAM, 2 GB swap). Un navegador del usuario
  permanece abierto (≈5 GB); la memoria se registra en lugar de controlarse.

## AUD. Auditoría de mecanismo y estado inicial (R4.1, R4.2, R2, R1.4)
Las seis arquitecturas y `d_dual`, n = 100, sin causa común ni pérdida. Cada nodo registra cada recepción
por entrada (`component_rev.py --log`) y el inyector registra cada kill/spawn.
- Estado inicial: fracción de intentos en que **cada arista** (entrada → receptor) tuvo una recepción en los
  0.5 s previos al inicio.
- Latencia real por componente: desde su spawn hasta la primera recepción de su salida en cada receptor.
- Línea de tiempo efectiva: un componente cuenta como operativo desde su primera recepción aguas abajo tras
  el spawn hasta su kill. La pérdida lógica efectiva se calcula con la misma `function_up`. Se compara
  t_obs con la pérdida lógica del rastreador (1.65 s fijos) y con la efectiva.
- `d_dual` (9 componentes): C1 y C2 como en E1a.

## MM. Independencia con tasas marginales igualadas (R4.5)
`d_parallel`, `r2oo3`, `cen`, `d_units`, n = 100, fallas independientes. Cada miembro de un grupo de tamaño g
falla con λ(1 + (g−1)·0.2), la tasa marginal que tiene en E2 con todo el grupo operativo. Predicción A_MM:
cadena independiente con esas tasas. Se informa C1 para A_MM y la comparación con la media observada en E2.

## CC40. Causa común con β = 0.4 (R1.8)
Mismas arquitecturas y grupos que E2, β = 0.4, n = 100. Predicciones A y A+CC(0.4). C5 y C6 como en E2.

## HZ y REL. Sensibilidad del umbral de pérdidas espurias (R2)
`d_series`, `d_parallel`, `r2oo3`, p = 0.3, n = 60.
- HZ: fuente a 100 Hz (0.5 s equivalen a 50 mensajes, no a 10). Hipótesis direccional: espurias < 5 %.
- REL: QoS Reliable a 20 Hz. La pérdida se aplica en la aplicación, después de la entrega por DDS, así que
  Reliable no puede recuperarla; hipótesis direccional: espurias no menores que en E3 a p = 0.3 por más de
  15 puntos.

## E1b-R. Réplicas adicionales de la celda (R1.6, R4.3, R4.4, R4.7, R4.8)
Tras los estudios de señal. Mismo código de celda; el controlador (`line_controller_rev.py`) solo añade el
tiempo monótono absoluto a cada línea de registro, y los nodos de la arquitectura son los instrumentados de AUD
(misma lógica). Al declarar un incidente se registra el estado de cada proceso (vivo, dormido, terminado).
La prueba de humo de una celda (`d_parallel`, 4.5 min, fuera de `results_cell/`) tuvo un incidente: todos los
procesos estaban reiniciados y la señal no volvió; esto motivó el registro del estado de procesos. Nominal de 10 min y tres réplicas nuevas de 41 min
(semillas 8000 + 100·réplica + índice). El inyector registra cada kill/spawn y el runner registra los
tiempos de cada incidente, parada y nuevo arranque de celda, para contar el tiempo completo de incidentes.
- Análisis por corrida (unidad independiente) con las seis corridas (3 originales + 3 nuevas) y con las tres nuevas solas.
- Tasa efectiva con todo el tiempo de reloj, incluidos arranques de celda tras incidentes.
- Pérdida de ciclo por paro: regresión de cajas por ventana sobre tiempo disponible y número de paros.
- Retardo de recuperación de producción: desde el spawn que restaura la función hasta MARCHA.
