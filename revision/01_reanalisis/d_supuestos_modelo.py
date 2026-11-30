"""Analisis de los supuestos del modelo (exploratorio, solo calculo; no usa tiempos de falla observados).

R1.3  aceleracion (rho = MTTR/MTTF) y tiempos de falla no exponenciales (Weibull, simulacion).
R1.4  tasas heterogeneas: B <= A para cualquier conjunto de tasas (comprobacion numerica de la propiedad de
      monotonia) y efecto de la razon lambda_enlace/lambda_nodo.
R1.8  curva de A+CC en beta, con E2 (beta = 0.2) y, si existe, CC40 (beta = 0.4).
R4.5  independencia con tasas marginales igualadas (A_MM) frente a A+CC, en funcion de beta.
R2    potencia de H1 y guia practica: beneficio de d_parallel sobre d_series segun kappa y beta.
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'revision' / '02_experimentos_rev'))
sys.path.insert(0, str(ROOT / 'ros2' / 'ros2_studies'))
from common import GROUPS, LAM, MTTR  # noqa: E402
from configs import failing, function_up  # noqa: E402
from predict_rev import CONFIGS_REV as C, availability, fpt_moments, mfpt  # noqa: E402

OUT = HERE / 'resultados'
L = 1.6613
MU = 1 / (MTTR + L)
rng = np.random.default_rng(11)
DISC = ['d_parallel', 'd_triangle', 'd_dual']

# 1. Tasas heterogeneas aleatorias ---------------------------------------------------------------
rows = []
for c in DISC + ['d_series', 'r2oo3', 'cen', 'd_units']:
    names = failing(C[c])
    for _ in range(500):
        lam = {n: LAM * np.exp(rng.uniform(np.log(1 / 3), np.log(3))) for n in names}
        mu = {n: MU * np.exp(rng.uniform(np.log(1 / 3), np.log(3))) for n in names}
        a, b = mfpt(C[c], lam, mu), mfpt(C[c], lam, mu, True)
        aa, ab = availability(C[c], lam, mu), availability(C[c], lam, mu, True)
        rows.append({'config': c, 'A': a, 'B': b, 'ratio_B_A': b / a, 'avA': aa, 'avB': ab, 'unav_ratio_B_A': (1 - ab) / (1 - aa)})
het = pd.DataFrame(rows)
het_sum = het.groupby('config').agg(n=('A', 'size'), B_le_A=('ratio_B_A', lambda x: float((x <= 1 + 1e-12).mean())),
                                    ratio_min=('ratio_B_A', 'min'), ratio_med=('ratio_B_A', 'median'), ratio_max=('ratio_B_A', 'max'),
                                    unav_ratio_med=('unav_ratio_B_A', 'median'), A_min=('A', 'min'), A_max=('A', 'max'))
het_sum.to_csv(OUT / 'd_heterogeneidad_resumen.csv')

# 2. Razon de tasas enlace/nodo -----------------------------------------------------------------
rows = []
for c in DISC:
    names = failing(C[c])
    for kappa in (0.01, 0.1, 0.25, 0.5, 1, 2, 4, 10):
        lam = {n: LAM * (kappa if C[c][n].is_link else 1) for n in names}
        a, b = mfpt(C[c], lam, MU), mfpt(C[c], lam, MU, True)
        rows.append({'config': c, 'kappa': kappa, 'A': a, 'B': b, 'err_B_pct': 100 * (b - a) / a,
                     'avA': availability(C[c], lam, MU), 'avB': availability(C[c], lam, MU, True)})
pd.DataFrame(rows).to_csv(OUT / 'd_razon_enlace_nodo.csv', index=False)

# 3. Aceleracion: rho = MTTR/MTTF -------------------------------------------------------------
rows = []
for c in DISC + ['r2oo3']:
    for rho in (1e-5, 1e-4, 1e-3, 1e-2, 0.03, 0.0944, 0.2, 0.3):
        mu = LAM / rho
        a, b = mfpt(C[c], LAM, mu), mfpt(C[c], LAM, mu, True)
        aa, ab = availability(C[c], LAM, mu), availability(C[c], LAM, mu, True)
        rows.append({'config': c, 'rho': rho, 'A_x_lambda': a * LAM, 'B_x_lambda': b * LAM, 'err_B_mfpt_pct': 100 * (b - a) / a,
                     'unavA': 1 - aa, 'unavB': 1 - ab, 'unav_ratio_B_A': (1 - ab) / (1 - aa)})
acc = pd.DataFrame(rows)
acc.to_csv(OUT / 'd_aceleracion_rho.csv', index=False)


# 4. Tiempos de falla Weibull con la misma media ----------------------------------------------
def sim_weibull(cfg, shape, series, n, L=L):
    from math import gamma
    names = failing(cfg)
    links = {x for x in names if cfg[x].is_link}
    scale = (1 / LAM) / gamma(1 + 1 / shape)

    def ok(up):
        if series and not all(up[x] for x in links):
            return False
        return function_up(cfg, up)
    out = np.empty(n)
    for k in range(n):
        fail = {m: scale * rng.weibull(shape) for m in names}
        rep = {}
        while True:
            times = {**fail, **rep}
            m = min(times, key=times.get)
            t = times[m]
            if m in fail:
                del fail[m]
                rep[m] = t + rng.exponential(MTTR) + L
            else:
                del rep[m]
                fail[m] = t + scale * rng.weibull(shape)
            if not ok({x: x in fail for x in names}):
                out[k] = t
                break
    return out


rows = []
for c in ('d_series', 'd_parallel', 'd_triangle', 'r2oo3'):
    for shape in (0.7, 1.0, 1.5, 2.0):
        for series in (False, True):
            if series and c in ('d_series', 'r2oo3'):
                continue
            x = sim_weibull(C[c], shape, series, 8000)
            rows.append({'config': c, 'shape': shape, 'model': 'B' if series else 'A', 'mfpt_sim': x.mean(),
                         'se': x.std(ddof=1) / np.sqrt(len(x)), 'exact_exp_chain': mfpt(C[c], LAM, MU, series)})
wb = pd.DataFrame(rows)
wb['diff_vs_exp_chain_pct'] = 100 * (wb.mfpt_sim - wb.exact_exp_chain) / wb.exact_exp_chain
wb.to_csv(OUT / 'd_weibull.csv', index=False)
wbp = wb.pivot_table(index=['config', 'shape'], columns='model', values='mfpt_sim')
wbp['err_B_pct'] = 100 * (wbp['B'] - wbp['A']) / wbp['A'] if 'B' in wbp else np.nan

# 5. beta: A+CC y A_MM ---------------------------------------------------------------------------
E2 = pd.read_csv(ROOT / 'ros2' / 'ros2_studies' / 'results' / 'E2_summary.csv').set_index('config')
rows = []
for c, g in GROUPS.items():
    names = failing(C[c])
    for beta in np.round(np.arange(0, 0.61, 0.05), 2):
        lam = {n: LAM for n in names}
        for G in g:
            for n in G:
                lam[n] = LAM * (1 + (len(G) - 1) * beta)
        rows.append({'config': c, 'beta': beta, 'A_indep': mfpt(C[c], LAM, MU), 'A_CC': mfpt(C[c], LAM, MU, groups=g, beta=beta),
                     'A_MM': mfpt(C[c], lam, MU)})
bt = pd.DataFrame(rows)
bt.to_csv(OUT / 'd_beta_curvas.csv', index=False)
mm = bt[bt.beta == 0.2].set_index('config')
mm['E2_obs'] = E2['mean']
mm['E2_lo'], mm['E2_hi'] = E2['lo'], E2['hi']
mm['share_of_gap_explained_by_intensity'] = (mm.A_indep - mm.A_MM) / (mm.A_indep - mm.E2_obs)
mm.to_csv(OUT / 'd_tasas_marginales_igualadas.csv')

# 6. Potencia de H1 y guia practica -----------------------------------------------------------
m_s, sd_s = fpt_moments(C['d_series'], LAM, MU)
m_p, sd_p = fpt_moments(C['d_parallel'], LAM, MU)
m_t, sd_t = fpt_moments(C['d_triangle'], LAM, MU)
from scipy import stats  # noqa: E402


def power(delta, s1, s2, n):
    se = np.sqrt((s1 ** 2 + s2 ** 2) / n)
    return stats.norm.sf(1.96 - delta / se)


def n_for(delta, s1, s2, pw=0.8):
    return int(np.ceil((stats.norm.ppf(0.975) + stats.norm.ppf(pw)) ** 2 * (s1 ** 2 + s2 ** 2) / delta ** 2))


pw = pd.DataFrame([
    {'hyp': 'H1', 'delta_A': m_p - m_s, 'sd1': sd_s, 'sd2': sd_p, 'power_n60': power(m_p - m_s, sd_s, sd_p, 60),
     'power_n160': power(m_p - m_s, sd_s, sd_p, 160), 'n_80pct': n_for(m_p - m_s, sd_s, sd_p),
     'n_80pct_for_obs_4.0s': n_for(4.0, sd_s, sd_p)},
    {'hyp': 'H2', 'delta_A': m_t - m_s, 'sd1': sd_s, 'sd2': sd_t, 'power_n60': power(m_t - m_s, sd_s, sd_t, 60),
     'power_n160': power(m_t - m_s, sd_s, sd_t, 160), 'n_80pct': n_for(m_t - m_s, sd_s, sd_t),
     'n_80pct_for_obs_2.3s': n_for(2.3, sd_s, sd_t)}])
pw.to_csv(OUT / 'd_potencia_H1_H2.csv', index=False)

rows = []
for kappa in (0.1, 0.25, 0.5, 1, 2, 4):
    for beta in (0.0, 0.1, 0.2, 0.4):
        lam_s = {n: LAM * (kappa if C['d_series'][n].is_link else 1) for n in failing(C['d_series'])}
        lam_p = {n: LAM * (kappa if C['d_parallel'][n].is_link else 1) for n in failing(C['d_parallel'])}
        ms = mfpt(C['d_series'], lam_s, MU)
        mp_ = mfpt(C['d_parallel'], lam_p, MU, groups=(('la', 'lb'),), beta=beta)
        avs = availability(C['d_series'], lam_s, MU)
        avp = availability(C['d_parallel'], lam_p, MU, groups=(('la', 'lb'),), beta=beta)
        rows.append({'kappa': kappa, 'beta': beta, 'mfpt_series': ms, 'mfpt_parallel': mp_, 'gain_mfpt_pct': 100 * (mp_ - ms) / ms,
                     'unav_series': 1 - avs, 'unav_parallel': 1 - avp, 'unav_reduction_pct': 100 * (1 - (1 - avp) / (1 - avs))})
gd = pd.DataFrame(rows)
gd.to_csv(OUT / 'd_guia_redundancia.csv', index=False)

pd.set_option('display.width', 250, 'display.max_columns', None)
print(het_sum.round(3).to_string())
print(pd.read_csv(OUT / 'd_razon_enlace_nodo.csv').round(2).to_string())
print(acc.round(4).to_string())
print(wbp.round(2).to_string())
print(mm.round(2).to_string())
print(pw.round(3).to_string())
print(gd.round(1).to_string())
