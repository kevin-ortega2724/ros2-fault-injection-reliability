# Desviaciones respecto a PROTOCOL_REV.md

## R1. Navegador cerrado entre la fase nominal y la réplica 1 de E1b-R

Durante los estudios de señal y la fase nominal de E1b-R (21:38–21:50 del 29-nov-2026) el navegador del usuario
estaba abierto (≈5 GB); al terminar la fase nominal el swap de 2 GB estaba lleno (84 MB libres) y quedaban ≈2.7 GB
de RAM disponibles, como en la desviación D2 del estudio original. A las 21:50 el usuario cerró el navegador:
quedaron 7.8 GB disponibles y 0.8 GB de swap libre. Las tres réplicas con fallas corrieron por tanto con menos
presión de memoria que E1b. La memoria se registra al inicio de cada intento (`*.events.csv`, fila `host`).
Esto se informa como condición distinta, no como reproducción de E1b, y permite comparar incidentes con y sin
presión de memoria.

**Corrección y resultado (30-nov-2026).** Según la fila `host` de cada intento, la réplica 1 arrancó a las 21:50 con
5.7 GB disponibles y swap lleno (el navegador se estaba cerrando); los reintentos posteriores de la réplica 1 ya tenían
≈8 GB, y las réplicas 2 y 3 arrancaron con >10 GB y swap libre. Hubo 11 incidentes (6 en la réplica 1, 5 en las réplicas
2–3), todos con todos los procesos vivos y con al menos una falla de descubrimiento en curso (`01_reanalisis/j_celda_rev.py`).
La presión de memoria no es necesaria para que ocurran incidentes.
