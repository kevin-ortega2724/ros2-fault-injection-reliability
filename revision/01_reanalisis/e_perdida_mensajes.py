"""Modelo analitico de perdidas espurias por perdida de mensajes (exploratorio; R2 QoS/frecuencia, R4.6).

Mecanismo del codigo (component.py / component_rev.py): cada nodo que falla (todos salvo fuente y monitor)
descarta cada llegada con probabilidad p ANTES de votar; un nodo acepta un numero de secuencia cuando k
entradas distintas le entregaron ese mismo numero; los duplicados (seq <= ultimo aceptado) se ignoran.
Para cada estado operativo x de la cadena, s(x) es la probabilidad exacta de que un mensaje llegue al monitor
(enumeracion de todos los patrones de descarte). Una perdida espuria ocurre cuando, tras un mensaje aceptado,
siguen K o mas mensajes perdidos (K = 10 a 20 Hz con umbral 0.5 s; K = 50 a 100 Hz). Tasa aproximada:
h(x) = f * s(x) * (1 - s(x))^K. Se anade h(x) como absorcion competidora a la cadena A.
"""
import itertools
import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'revision' / '02_experimentos_rev'))
sys.path.insert(0, str(ROOT / 'ros2' / 'ros2_studies'))
from common import LAM, MTTR  # noqa: E402
from configs import SINK, SOURCE, failing  # noqa: E402
from predict_rev import CONFIGS_REV as C, full_generator, ok_fn  # noqa: E402

OUT = HERE / 'resultados'
L = 1.6613
MU = 1 / (MTTR + L)


def survival(cfg, up, p):
    """Probabilidad exacta de que un numero de secuencia sea aceptado por el monitor."""
    edges = [(n, i) for n, comp in cfg.items() if n != SINK for i in comp.inputs]
    total = 0.0
    for pattern in itertools.product((False, True), repeat=len(edges)):
        drop = dict(zip(edges, pattern))
        prob = np.prod([p if d else 1 - p for d in pattern])
        acc = {SOURCE: True}
        for n, comp in cfg.items():
            if n == SINK:
                got = sum(acc.get(i, False) for i in comp.inputs)
            else:
                got = sum(acc.get(i, False) and not drop[(n, i)] for i in comp.inputs)
            acc[n] = (up.get(n, True)) and got >= comp.k
        total += prob * acc[SINK]
    return total


def predict(c, p, f, K):
    cfg = C[c]
    Q, states, names = full_generator(cfg, LAM, MU)
    ok = ok_fn(cfg, names, False)
    U = [i for i, s in enumerate(states) if ok(s)]
    T = Q[np.ix_(U, U)]
    h = np.array([(lambda s: f * s * (1 - s) ** K)(survival(cfg, dict(zip(names, states[i])), p)) for i in U])
    M = -T + np.diag(h)
    start = U.index(states.index(tuple([True] * len(names))))
    mean = np.linalg.solve(M, np.ones(len(U)))[start]
    p_spur = np.linalg.solve(M, h)[start]
    s_all = survival(cfg, {n: True for n in names}, p)
    return mean, p_spur, s_all


E3 = pd.read_csv(ROOT / 'ros2' / 'ros2_studies' / 'results' / 'E3_summary.csv')
rows = []
for c in ('d_series', 'd_parallel', 'r2oo3'):
    for p in (0.1, 0.2, 0.3):
        for K in (9, 10):
            m, ps, s = predict(c, p, 20, K)
            rows.append({'config': c, 'p': p, 'f_hz': 20, 'K': K, 's_all_up': s, 'pred_mean': m, 'pred_spurious_pct': 100 * ps})
pred = pd.DataFrame(rows)
print(E3.columns.tolist())
obs = E3.rename(columns={'loss': 'p'})[['config', 'p', 'mean', 'spur']]
val = pred.merge(obs, on=['config', 'p'], how='left')
val.to_csv(OUT / 'e_modelo_perdida_validacion_E3.csv', index=False)

# Predicciones para HZ (100 Hz, K=50) y REL (Reliable, 20 Hz: la descarta es de aplicacion, K=10), p=0.3
fut = []
for c in ('d_series', 'd_parallel', 'r2oo3'):
    m, ps, s = predict(c, 0.3, 100, 50)
    fut.append({'study': 'HZ', 'config': c, 'p': 0.3, 'f_hz': 100, 'K': 50, 'pred_mean': m, 'pred_spurious_pct': 100 * ps})
    m, ps, s = predict(c, 0.3, 20, 10)
    fut.append({'study': 'REL', 'config': c, 'p': 0.3, 'f_hz': 20, 'K': 10, 'pred_mean': m, 'pred_spurious_pct': 100 * ps})
fut = pd.DataFrame(fut)
path = OUT / 'e_predicciones_HZ_REL.csv'
if not path.exists():
    fut.to_csv(path, index=False)
    (OUT / 'e_predicciones_HZ_REL.timestamp').write_text(time.strftime('%Y-%m-%dT%H:%M:%S') + ' (antes de analizar HZ/REL)\n')

# Umbral de p en el que las espurias superan 5 %, por frecuencia
thr = []
for c in ('d_series', 'd_parallel', 'r2oo3'):
    for f, K in ((10, 5), (20, 10), (50, 25), (100, 50)):
        ps_grid = np.round(np.arange(0.02, 0.81, 0.02), 2)
        share = [predict(c, p, f, K)[1] for p in ps_grid]
        above = [p for p, s in zip(ps_grid, share) if s > 0.05]
        thr.append({'config': c, 'f_hz': f, 'K': K, 'p_threshold_5pct': above[0] if above else np.nan})
thr = pd.DataFrame(thr)
thr.to_csv(OUT / 'e_umbral_p_por_frecuencia.csv', index=False)
pd.set_option('display.width', 250, 'display.max_columns', None)
print(val.round(3).to_string())
print(fut.round(3).to_string())
print(thr.pivot(index='config', columns='f_hz', values='p_threshold_5pct'))
