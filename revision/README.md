# Revision material (version 1.1.0)

Data and code of the exploratory studies run during peer review of "Redundant Links Are Not Series Elements:
Fault-Injection Evidence from ROS 2 Control Architectures". Nothing in `../ros2/` was changed. No manuscript text is included.
Folder names are those used during the work (Spanish): `01_reanalisis` = analysis, `02_experimentos_rev` = revision experiments.

## `02_experimentos_rev/` — experiments
* `PROTOCOL_REV.md`, `freeze_rev.json` (SHA-256 of protocol and code, frozen 2026-11-29), `predicciones_congeladas.txt`
  (predictions fixed before measurement), `DEVIATIONS_REV.md`.
* Code: `component_rev.py`, `predict_rev.py`, `run_rev.py` (signal studies), `run_cell_rev.py` and
  `line_controller_rev.py` (cell). They import the modules in `../ros2/`.
* `results/`: `AUD_*` mechanism audit, six architectures plus the composite `d_dual`, n = 100 each; `logs/AUD_*/` holds
  one log per process with every message received (`R <monotonic time> <input> <sequence number> <accepted>`) and
  `events.csv` with every kill and restart. `MM_*` independent failures at matched marginal rates; `CC40_*` common-cause
  factor 0.4; `HZ_*` 100 Hz source, p = 0.3; `REL_*` Reliable QoS, p = 0.3; `latency.json` restart-latency calibration;
  `run_rev.log` task log with host memory and load. Trial columns: `t_obs` time to signal loss at the monitor,
  `t_logical` logical loss according to the injector tracker (empty = spurious loss), `t0` monotonic start,
  `mem_avail_mb`, `swap_free_mb`, `load1`.
* `results_cell/`: study E1b-R, three additional production replicates: controller logs with absolute monotonic time
  (`@<time>`), injector events, cell restarts and process states at incidents (`*.events.csv`), and per-process
  message logs (`logs/<attempt>/`).

## `01_reanalisis/` — analysis
Scripts that produce every new number of the revised article; `resultados/` holds their output tables and
`literatura/` the OpenAlex query log, 972 candidate records with abstracts and a script that reproduces the screening
counts. Run from `01_reanalisis/` with `python3 <script>.py` (numpy, scipy, pandas, statsmodels, matplotlib; no ROS).

| Script | Content |
|---|---|
| `a_senal.py` | Decomposition of the r2oo3 gap, multiplicity of C1, KS tests, pilot deviation |
| `c_produccion.py` | Runs as unit of analysis, full time accounting, cycle loss, effective latency |
| `d_supuestos_modelo.py` | Acceleration, Weibull, heterogeneous rates, link/node ratio, β curves, power |
| `e_perdida_mensajes.py` | Analytical message-loss model; predictions for HZ/REL saved before the data |
| `f_procesos_incidentes.py` | Processes per architecture vs incidents (E1b) |
| `g_auditoria.py` | AUD: initial state per connection, measured latencies, effective timeline |
| `h_estudios_rev.py` | MM, CC40, HZ, REL |
| `j_celda_rev.py`, `k_paro_extra.py`, `l_figura_incidentes.py` | E1b-R: discovery failures, incidents, measured recovery delays, Figure A4 |

Random seeds are fixed. Faults are emulated process crashes at accelerated rates; the data do not describe hardware
failure rates. To repeat the experiments: ROS 2 Humble environment as in the main README, then from
`02_experimentos_rev/`: `python3 run_rev.py results` and `python3 run_cell_rev.py results_cell` (overwrites the data).
