"""Analisis del estudio AUD (PROTOCOL_REV.md): estado inicial, latencia real por componente y linea de tiempo efectiva.

R4.1  ¿cada arista (entrada -> receptor) estaba entregando al inicio de cada intento?
R4.2  r2oo3: ¿cuanto de t_obs - t_logical se explica con los tiempos reales de recuperacion y las entradas del votante?
R1.4  latencia de reinicio por componente y prediccion A con mu_i = 1/(4 s + L_i) (heterogenea, medida).
R2    mecanismos DDS: descubrimiento tras reinicio (S: arranque del proceso; primera recepcion aguas abajo).
Uso: python3 g_auditoria.py [dir_results]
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
from common import LAM, MTTR  # noqa: E402
from configs import SINK, SOURCE, failing, function_up  # noqa: E402
from predict_rev import CONFIGS_REV as C, mfpt  # noqa: E402

RES = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'revision' / '02_experimentos_rev' / 'results'
OUT = HERE / 'resultados'
FRESH = 0.5
ARCHS = ['d_series', 'd_parallel', 'd_triangle', 'd_units', 'r2oo3', 'cen', 'd_dual']


def load_rx(logdir, cfg):
    """Recepciones por receptor: dict (emisor, receptor) -> array de tiempos ordenados."""
    rx = {}
    for recv in list(failing(cfg)) + [SINK]:
        f = logdir / f'{recv}.log'
        if not f.exists():
            continue
        d = pd.read_csv(f, sep=' ', header=None, names=['k', 't', 'src', 'seq', 'acc'], on_bad_lines='skip', engine='c',
                        dtype={'k': str, 'src': str})
        d = d[d.k == 'R']
        for src, g in d.groupby('src'):
            rx[(src, recv)] = np.sort(g.t.astype(float).values)
    return rx


def load_events(logdir):
    ev = pd.read_csv(logdir / 'events.csv')
    trials, cur = [], None
    for _, r in ev.iterrows():
        if r.event == 'trial':
            cur = {'trial': int(r['name']), 'kills': [], 'spawns': []}
            trials.append(cur)
        elif r.event == 'start':
            cur['t0'] = float(r.t)
        elif r.event in ('kill', 'spawn'):
            cur[r.event + 's'].append((r['name'], float(r.t)))
        elif r.event in ('end', 'censor'):
            cur['end'] = float(r.t)
    return [t for t in trials if 'end' in t]


def first_after(arr, t, until=np.inf):
    i = np.searchsorted(arr, t)
    return arr[i] if i < len(arr) and arr[i] < until else np.nan


def analyse(c):
    cfg = C[c]
    names = failing(cfg)
    logdir = RES / 'logs' / f'AUD_{c}'
    rows_csv = pd.read_csv(RES / f'AUD_{c}.csv')
    rx = load_rx(logdir, cfg)
    trials = load_events(logdir)
    edges = [(i, n) for n, comp in cfg.items() for i in comp.inputs]
    out_edges = {n: [(i, j) for (i, j) in edges if i == n] for n in names}
    init_rows, lat_rows, tl_rows = [], [], []
    for tr in trials:
        t0 = tr['t0']
        stale, delay = [], []
        for e in edges:
            arr = rx.get(e, np.array([]))
            i = np.searchsorted(arr, t0) - 1
            if i < 0 or t0 - arr[i] > FRESH:
                stale.append(f'{e[0]}>{e[1]}')
                delay.append(first_after(arr, t0) - t0)
        init_rows.append({'config': c, 'trial': tr['trial'], 'all_edges_fresh': not stale, 'stale': ';'.join(stale),
                          'max_delay_to_first_rx_s': max(delay) if delay else 0.0})
        # latencia real: spawn -> primera recepcion aguas abajo (cada arista de salida)
        kills = sorted(tr['kills'], key=lambda x: x[1])
        spawns = sorted(tr['spawns'], key=lambda x: x[1])
        eff_up = {}
        for name, ts in spawns:
            nxt_kill = min([tk for n2, tk in kills if n2 == name and tk > ts], default=np.inf)
            firsts = [first_after(rx.get(e, np.array([])), ts, nxt_kill) for e in out_edges[name]]
            inputs_ok = [first_after(rx.get((i, name), np.array([])), ts, nxt_kill) for i in cfg[name].inputs]
            f = np.nanmin(firsts) if np.any(~np.isnan(firsts)) else np.nan
            eff_up.setdefault(name, []).append((ts, f))
            lat_rows.append({'config': c, 'trial': tr['trial'], 'name': name, 'link': cfg[name].is_link, 'k': cfg[name].k,
                             'spawn': ts, 'lat_out': f - ts, 'lat_in': np.nanmin(inputs_ok) - ts if np.any(~np.isnan(inputs_ok)) else np.nan,
                             'censored_by_kill_or_end': np.isnan(f)})
        # linea de tiempo efectiva: abajo desde kill hasta primera recepcion aguas abajo tras el spawn
        changes = [(tk, n, False) for n, tk in kills]
        for n, lst in eff_up.items():
            changes += [(f, n, True) for ts, f in lst if not np.isnan(f)]
        changes.sort()
        up = {n: True for n in names}
        t_eff = np.nan
        for t, n, s in changes:
            up[n] = s
            if t > tr['end'] + 5:
                break
            if not function_up(cfg, up):
                t_eff = t - t0
                break
        row = rows_csv[rows_csv.trial == tr['trial']].iloc[0]
        tl_rows.append({'config': c, 'trial': tr['trial'], 't_obs': row.t_obs, 't_logical': row.t_logical, 't_eff': t_eff})
    return pd.DataFrame(init_rows), pd.DataFrame(lat_rows), pd.DataFrame(tl_rows), rows_csv


def boot(x, n=10000, rng=np.random.default_rng(3)):
    x = np.asarray(x)
    return np.percentile(rng.choice(x, (n, len(x))).mean(1), [2.5, 97.5])


def main():
    inits, lats, tls, summ = [], [], [], []
    lat_sig = json.loads((RES / 'latency.json').read_text()) if (RES / 'latency.json').exists() else []
    L_new = float(np.mean(lat_sig)) if lat_sig else np.nan
    for c in ARCHS:
        if not (RES / 'logs' / f'AUD_{c}' / 'events.csv').exists():
            continue
        i, l, t, d = analyse(c)
        inits.append(i), lats.append(l), tls.append(t)
        lo, hi = boot(d.t_obs)
        mu0 = 1 / (MTTR + 1.661)
        A, B = mfpt(C[c], LAM, mu0), mfpt(C[c], LAM, mu0, True)
        A_new = mfpt(C[c], LAM, 1 / (MTTR + L_new)) if L_new == L_new else np.nan
        # mu_i con la latencia media medida para cada componente en este estudio
        Li = l[~l.censored_by_kill_or_end].groupby('name').lat_out.mean()
        mu_i = {n: 1 / (MTTR + Li.get(n, 1.661)) for n in failing(C[c])}
        A_het = mfpt(C[c], LAM, mu_i)
        err = 100 * (A - d.t_obs.mean()) / d.t_obs.mean()
        summ.append({'config': c, 'n': len(d), 'mean': d.t_obs.mean(), 'lo': lo, 'hi': hi, 'A': A, 'err_A_pct': err,
                     'C1': bool(lo <= A <= hi or abs(err) <= 15), 'B': B, 'B_in': bool(lo <= B <= hi),
                     'C2_B_rejected': bool(A != B and not lo <= B <= hi and lo <= A <= hi),
                     'A_with_new_L': A_new, 'A_het_measured_L': A_het, 'err_A_het_pct': 100 * (A_het - d.t_obs.mean()) / d.t_obs.mean(),
                     'init_all_fresh_pct': 100 * i.all_edges_fresh.mean(),
                     'obs_minus_logical_mean': (t.t_obs - t.t_logical).mean(), 'obs_minus_eff_mean': (t.t_obs - t.t_eff).mean(),
                     'n_obs_after_logical_gt2': int(((t.t_obs - t.t_logical) > 2).sum()),
                     'n_obs_after_eff_gt2': int(((t.t_obs - t.t_eff) > 2).sum()),
                     'logical_mean': t.t_logical.mean(), 'eff_mean': t.t_eff.mean(),
                     'mem_min_mb': d.mem_avail_mb.min(), 'load1_mean': d.load1.mean()})
    if not summ:
        print('sin datos AUD')
        return
    inits, lats, tls, summ = pd.concat(inits), pd.concat(lats), pd.concat(tls), pd.DataFrame(summ)
    inits.to_csv(OUT / 'g_estado_inicial.csv', index=False)
    lats.to_csv(OUT / 'g_latencias_componentes.csv', index=False)
    tls.to_csv(OUT / 'g_linea_tiempo_efectiva.csv', index=False)
    summ.to_csv(OUT / 'g_resumen_AUD.csv', index=False)
    ok = lats[~lats.censored_by_kill_or_end]
    lat_tab = ok.groupby(['config', 'name']).lat_out.describe(percentiles=[.05, .5, .95])
    lat_tab['lat_in_median'] = ok.groupby(['config', 'name']).lat_in.median()
    lat_tab.to_csv(OUT / 'g_latencias_resumen.csv')
    pd.set_option('display.width', 250, 'display.max_columns', None)
    print(summ.round(3).T.to_string())
    print(lat_tab.round(3).to_string())
    print('L calibracion nueva:', round(L_new, 3), 'n =', len(lat_sig))
    print('Estado inicial: aristas no frescas mas frecuentes')
    print(inits[~inits.all_edges_fresh].stale.str.split(';').explode().value_counts().head(10))
    print('Retardo maximo hasta la primera recepcion de una arista no fresca (s):')
    print(inits[~inits.all_edges_fresh].max_delay_to_first_rx_s.describe())


if __name__ == '__main__':
    main()
