"""Analisis de MM, CC40, HZ y REL (PROTOCOL_REV.md; exploratorios). Espuria = sin perdida logica (como analyze.py).

MM    (R4.5) independencia con tasas marginales igualadas, frente a A_MM y frente a la media de E2.
CC40  (R1.8) beta = 0.4: C5 (A independiente fuera del IC) y C6 (A+CC adecuada).
HZ    (R2)   100 Hz, p = 0.3; REL (R2) QoS Reliable, p = 0.3; ambos frente a E3 p = 0.3 y al modelo analitico.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'revision' / '02_experimentos_rev'))
sys.path.insert(0, str(ROOT / 'ros2' / 'ros2_studies'))
from common import GROUPS, LAM, MTTR  # noqa: E402
from configs import failing  # noqa: E402
from predict_rev import CONFIGS_REV as C, mfpt  # noqa: E402

RES = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'revision' / '02_experimentos_rev' / 'results'
E = ROOT / 'ros2' / 'ros2_studies' / 'results'
OUT = HERE / 'resultados'
MU = 1 / (MTTR + 1.661)
rng = np.random.default_rng(5)


def boot(x, n=10000):
    x = np.asarray(x, float)
    return rng.choice(x, (n, len(x))).mean(1)


def ci(b):
    return np.percentile(b, [2.5, 97.5])


def get(name):
    f = RES / f'{name}.csv'
    return pd.read_csv(f) if f.exists() else None


rows = []
for c, g in GROUPS.items():
    lam = {n: LAM for n in failing(C[c])}
    for G in g:
        for n in G:
            lam[n] = LAM * (1 + (len(G) - 1) * 0.2)
    A, A_MM = mfpt(C[c], LAM, MU), mfpt(C[c], lam, MU)
    A_CC2, A_CC4 = mfpt(C[c], LAM, MU, groups=g, beta=0.2), mfpt(C[c], LAM, MU, groups=g, beta=0.4)
    e2 = pd.read_csv(E / f'E2_{c}.csv').t_obs.values
    mm, cc = get(f'MM_{c}'), get(f'CC40_{c}')
    r = {'config': c, 'A': A, 'A_MM': A_MM, 'A_CC0.2': A_CC2, 'A_CC0.4': A_CC4, 'E2_mean': e2.mean()}
    if mm is not None and len(mm):
        b = boot(mm.t_obs)
        lo, hi = ci(b)
        d = ci(boot(mm.t_obs) - boot(e2))
        r.update({'MM_n': len(mm), 'MM_mean': mm.t_obs.mean(), 'MM_lo': lo, 'MM_hi': hi,
                  'err_A_MM_pct': 100 * (A_MM - mm.t_obs.mean()) / mm.t_obs.mean(),
                  'C1_A_MM': bool(lo <= A_MM <= hi or abs(A_MM - mm.t_obs.mean()) / mm.t_obs.mean() <= .15),
                  'A_CC_in_MM_CI': bool(lo <= A_CC2 <= hi),
                  'MM_minus_E2': mm.t_obs.mean() - e2.mean(), 'MM_minus_E2_lo': d[0], 'MM_minus_E2_hi': d[1],
                  'MM_spur_pct': 100 * mm.t_logical.isna().mean()})
    if cc is not None and len(cc):
        lo, hi = ci(boot(cc.t_obs))
        m = cc.t_obs.mean()
        r.update({'CC40_n': len(cc), 'CC40_mean': m, 'CC40_lo': lo, 'CC40_hi': hi,
                  'err_A_vs_CC40_pct': 100 * (A - m) / m, 'C5_A_rejected': bool(not lo <= A <= hi),
                  'err_ACC_vs_CC40_pct': 100 * (A_CC4 - m) / m, 'C6_ACC_ok': bool(lo <= A_CC4 <= hi or abs(A_CC4 - m) / m <= .15),
                  'CC40_spur_pct': 100 * cc.t_logical.isna().mean()})
    rows.append(r)
cc_tab = pd.DataFrame(rows)
cc_tab.to_csv(OUT / 'h_MM_CC40.csv', index=False)

pred = pd.read_csv(OUT / 'e_predicciones_HZ_REL.csv')
rows = []
for study in ('HZ', 'REL'):
    for c in ('d_series', 'd_parallel', 'r2oo3'):
        d = get(f'{study}_{c}')
        e3 = pd.read_csv(E / f'E3_{c}_p30.csv')
        A = mfpt(C[c], LAM, MU)
        r = {'study': study, 'config': c, 'A': A, 'E3_p30_mean': e3.t_obs.mean(), 'E3_p30_spur_pct': 100 * e3.t_logical.isna().mean()}
        pr = pred[(pred.study == study) & (pred.config == c)].iloc[0]
        r.update({'model_pred_mean': pr.pred_mean, 'model_pred_spur_pct': pr.pred_spurious_pct})
        if d is not None and len(d):
            lo, hi = ci(boot(d.t_obs))
            sp = d.t_logical.isna().to_numpy(float)
            dsp = ci(boot(sp) - boot(e3.t_logical.isna().to_numpy(float)))
            r.update({'n': len(d), 'mean': d.t_obs.mean(), 'lo': lo, 'hi': hi, 'err_A_pct': 100 * (A - d.t_obs.mean()) / d.t_obs.mean(),
                      'C1': bool(lo <= A <= hi or abs(A - d.t_obs.mean()) / d.t_obs.mean() <= .15), 'spur_pct': 100 * sp.mean(),
                      'spur_minus_E3_lo': 100 * dsp[0], 'spur_minus_E3_hi': 100 * dsp[1]})
        rows.append(r)
q = pd.DataFrame(rows)
q.to_csv(OUT / 'h_HZ_REL.csv', index=False)
pd.set_option('display.width', 250, 'display.max_columns', None)
print(cc_tab.round(2).T.to_string())
print(q.round(2).to_string())
