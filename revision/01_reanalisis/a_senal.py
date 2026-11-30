"""Reanalisis (exploratorio) de los datos de senal existentes: piloto y E1a.

R1.7, R2, R4.2  discrepancia de r2oo3: descomposicion de la brecha, variabilidad del calendario de fallas
                y multiplicidad de C1 en seis arquitecturas.
R1.5            desviacion del piloto en cen (24 intentos originales frente a 36 repetidos).
Salida: resultados/a_*.csv y resumen en pantalla.
"""
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from scipy.linalg import expm

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'revision' / '02_experimentos_rev'))
sys.path.insert(0, str(ROOT / 'ros2' / 'ros2_studies'))
from common import LAM, MTTR, ORDER  # noqa: E402
from configs import CONFIGS, failing, function_up  # noqa: E402
from predict_rev import fpt_moments, mfpt  # noqa: E402

OUT = HERE / 'resultados'
OUT.mkdir(exist_ok=True)
E1 = ROOT / 'ros2' / 'ros2_studies' / 'results'
PIL = ROOT / 'ros2' / 'ros2_pilot' / 'results'
L = float(np.mean(json.loads((E1 / 'latency.json').read_text())))
MU = 1 / (MTTR + L)
rng = np.random.default_rng(20261129)


def boot_ci(x, n=10000):
    x = np.asarray(x)
    m = rng.choice(x, (n, len(x))).mean(1)
    return np.percentile(m, [2.5, 97.5])


def injector_logical(cfg, n, fixed=1.65):
    """Primer paso logico del inyector sin ROS: falla exp(60 s), reparacion exp(4 s) + 1.65 s fijos."""
    names = failing(cfg)
    out = np.empty(n)
    for k in range(n):
        fail = {m: rng.exponential(1 / LAM) for m in names}
        rep = {}
        while True:
            times = {**fail, **rep}
            m = min(times, key=times.get)
            t = times[m]
            if m in fail:
                del fail[m]
                rep[m] = t + rng.exponential(MTTR) + fixed
            else:
                del rep[m]
                fail[m] = t + rng.exponential(1 / LAM)
            if not function_up(cfg, {x: x in fail for x in names}):
                out[k] = t
                break
    return out


# 1. Descomposicion de la brecha en E1a ------------------------------------------------------------
rows = []
for c in ORDER:
    d = pd.read_csv(E1 / f'E1_{c}.csv')
    a = mfpt(CONFIGS[c], LAM, MU)
    m_exact, sd_exact = fpt_moments(CONFIGS[c], LAM, MU)
    sim = injector_logical(CONFIGS[c], 20000)
    tl = d.t_logical.dropna()
    se_inj = sim.std(ddof=1) / np.sqrt(len(tl))
    z = (tl.mean() - sim.mean()) / se_inj
    rows.append({'config': c, 'n': len(d), 'pred_A': a, 'sd_A_exact': sd_exact, 'obs_mean': d.t_obs.mean(),
                 'logical_mean': tl.mean(), 'injector_sim_mean': sim.mean(),
                 'gap_total': d.t_obs.mean() - a,
                 'gap_schedule': tl.mean() - a,
                 'gap_ros': (d.t_obs - d.t_logical).mean(),
                 'n_signal_after_2s': int(((d.t_obs - d.t_logical) > 2).sum()),
                 'n_spurious': int(((d.t_logical - d.t_obs) > 2).sum() + d.t_logical.isna().sum()),
                 'z_logical_vs_injector': z, 'p_logical_two_sided': 2 * stats.norm.sf(abs(z))})
dec = pd.DataFrame(rows)
dec.to_csv(OUT / 'a_E1a_descomposicion_brecha.csv', index=False)

# 2. Multiplicidad: probabilidad de que C1 falle aun si el modelo A es exacto -------------------------
# Se muestrea de la distribucion exacta de primer paso (fase-tipo) por inversion en una malla.
def sampler(cfg):
    _, T, start = mfpt(cfg, LAM, MU, return_all=True)
    grid = np.linspace(0, 1200, 24001)
    step = expm(T * (grid[1] - grid[0]))
    v = np.zeros(len(T))
    v[start] = 1
    surv = np.empty(len(grid))
    for i in range(len(grid)):
        surv[i] = v.sum()
        v = v @ step
    cdf = 1 - surv
    return lambda size: np.interp(rng.random(size), cdf, grid)


SIMS, N = 4000, 160
fails = {}
for c in ORDER:
    draw = sampler(CONFIGS[c])
    a = mfpt(CONFIGS[c], LAM, MU)
    x = draw((SIMS, N))
    m, se = x.mean(1), x.std(1, ddof=1) / np.sqrt(N)
    outside = (a < m - 1.96 * se) | (a > m + 1.96 * se)
    fails[c] = outside & (np.abs(a - m) / m > 0.15)
    fails[c + '_out'] = outside
mult = pd.DataFrame({'config': ORDER,
                     'P_outside_CI_if_A_true': [fails[c + '_out'].mean() for c in ORDER],
                     'P_C1_fails_if_A_true': [fails[c].mean() for c in ORDER]})
any_out = np.any([fails[c + '_out'] for c in ORDER], axis=0).mean()
any_c1 = np.any([fails[c] for c in ORDER], axis=0).mean()
mult.loc[len(mult)] = ['ANY_of_6', any_out, any_c1]
mult.to_csv(OUT / 'a_multiplicidad_C1.csv', index=False)

# 3. r2oo3: piloto + E1a agrupados y KS de E1a ------------------------------------------------------
pil = pd.read_csv(PIL / 'trials_r2oo3.csv').t_obs
e1 = pd.read_csv(E1 / 'E1_r2oo3.csv').t_obs
pooled = np.concatenate([pil, e1])
lo, hi = boot_ci(pooled)
a = mfpt(CONFIGS['r2oo3'], LAM, MU)
ks_rows = []
for c in ORDER:
    d = pd.read_csv(E1 / f'E1_{c}.csv').t_obs.values
    for series in (False, True):
        _, T, start = mfpt(CONFIGS[c], LAM, MU, series, return_all=True)

        def cdf(t, T=T, start=start):
            t = np.atleast_1d(t)
            return np.array([1 - expm(T * s)[start].sum() for s in t])
        D, p = stats.kstest(d, cdf)
        ks_rows.append({'config': c, 'model': 'B' if series else 'A', 'D': D, 'p': p})
ks = pd.DataFrame(ks_rows)
order = np.argsort(ks.p.values)
adj = np.empty(len(ks))
running = 0
for rank, idx in enumerate(order):
    running = max(running, (len(ks) - rank) * ks.p.values[idx])
    adj[idx] = min(1, running)
ks['p_holm'] = adj
ks.to_csv(OUT / 'a_E1a_ks.csv', index=False)

# 4. Piloto cen: 24 originales frente a 36 repetidos ------------------------------------------------
cen = pd.read_csv(PIL / 'trials_cen.csv')
first, rest = cen.t_obs[:24].values, cen.t_obs[24:].values
diff = first.mean() - rest.mean()
allx = np.concatenate([first, rest])
perm = np.array([(lambda p: p[:24].mean() - p[24:].mean())(rng.permutation(allx)) for _ in range(20000)])
a_cen = mfpt(CONFIGS['cen'], LAM, MU)
cen_rows = []
for name, x in (('first_24', first), ('repeated_36', rest), ('all_60', allx)):
    lo_, hi_ = boot_ci(x)
    err = 100 * (a_cen - x.mean()) / x.mean()
    cen_rows.append({'subset': name, 'n': len(x), 'mean': x.mean(), 'lo': lo_, 'hi': hi_, 'A': a_cen, 'err_A_pct': err,
                     'C1': bool(lo_ <= a_cen <= hi_ or abs(err) <= 15), 'kills_mean': cen.kills[:24].mean() if name == 'first_24' else (cen.kills[24:].mean() if name == 'repeated_36' else cen.kills.mean())})
cen_tab = pd.DataFrame(cen_rows)
cen_tab['perm_p_diff'] = np.mean(np.abs(perm) >= abs(diff))
cen_tab['mannwhitney_p'] = stats.mannwhitneyu(first, rest).pvalue
cen_tab['ks2_p'] = stats.ks_2samp(first, rest).pvalue
cen_tab.to_csv(OUT / 'a_piloto_cen_desviacion.csv', index=False)

pd.set_option('display.width', 250, 'display.max_columns', None)
print(dec.round(3).to_string())
print(mult.round(4).to_string())
print(f'r2oo3 piloto+E1a: n={len(pooled)} media={pooled.mean():.2f} IC={lo:.2f}-{hi:.2f} A={a:.2f} err={100*(a-pooled.mean())/pooled.mean():.1f}%')
print(ks.round(4).to_string())
print(cen_tab.round(3).to_string())
