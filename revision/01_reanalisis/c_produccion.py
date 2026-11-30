"""Reanalisis (exploratorio) de E1b y, si existe, de E1b-R (replicas nuevas).

R1.6, R4.4  corrida como unidad de analisis (t con medias de replica, prueba contra A y B, modelo mixto e ICC).
R4.3        tiempo completo de incidentes, incluido el reinicio de la celda (horas de creacion/modificacion de
            los registros en los datos originales; eventos registrados en E1b-R).
R4.7        sensibilidad de la prediccion de produccion a L y L efectiva desde la duracion de los paros.
R4.8        perdida de ciclo por paro y descomposicion del error de tasa (disponibilidad frente a ciclo).
Uso: python3 c_produccion.py [dir_E1b-R]
"""
import glob
import os
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.formula.api as smf
import warnings
warnings.filterwarnings('ignore')
from scipy import optimize, stats

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'revision' / '02_experimentos_rev'))
sys.path.insert(0, str(ROOT / 'ros2' / 'ros2_studies'))
from common import LAM, MTTR, ORDER, WARMUP, WINDOW  # noqa: E402
from configs import CONFIGS  # noqa: E402
from predict_rev import availability, mean_down_episode  # noqa: E402

OUT = HERE / 'resultados'
ORIG = ROOT / 'ros2' / 'ros2_studies' / 'results'
REV = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'revision' / '02_experimentos_rev' / 'results_cell'
L_SIG = 1.6613
rng = np.random.default_rng(7)
# Ciclo del brazo (line_controller.py): duraciones de cada paso en s
STEPS = np.array([1.2, 1.2, 3.0, 1.2, 1.2, 3.0])


def parse(path):
    boxes, up, last, inc, abs_t = [], [], 0.0, None, []
    for line in Path(path).read_text().splitlines():
        if line.startswith('INCIDENTE'):
            inc = line.split()[1]
            continue
        m = re.match(r'(\d+\.\d+) (.*?)(?: @(\d+\.\d+))?$', line)
        if m:
            last = float(m[1])
            if m[3]:
                abs_t.append((last, float(m[3])))
            if m[2].startswith('deja '):
                boxes.append(last)
            elif m[2] in ('MARCHA', 'PARO'):
                up.append((last, m[2] == 'MARCHA'))
    return np.array(boxes), up, last, inc, abs_t


def on_time(up, a, b):
    state = [s for t, s in up if t <= a]
    state, cur, on = (state[-1] if state else False), a, 0.0
    for t, s in up:
        if a < t < b:
            on += (t - cur) if state else 0
            cur, state = t, s
    return on + ((b - cur) if state else 0)


# Las horas de modificacion/creacion de los registros de la celda acotan los reinicios de E1b (el runner original no
# los registraba). Una copia o un git clone las pierde, asi que se guardan una vez en tiempos_archivos.csv
# (tomadas de los archivos originales) y se leen de ahi si existe.
TIMES_CSV = Path(__file__).resolve().parent / 'tiempos_archivos.csv'
_TIMES = pd.read_csv(TIMES_CSV).set_index(['source', 'file']) if TIMES_CSV.exists() else None
_NEW_TIMES = []


def file_times(source, f):
    key = (source, Path(f).name)
    if _TIMES is not None and key in _TIMES.index:
        row = _TIMES.loc[key]
        return float(row.mtime), float(row.birth)
    st = os.stat(f)
    out = (st.st_mtime, getattr(st, 'st_birthtime', np.nan))
    _NEW_TIMES.append({'source': source, 'file': Path(f).name, 'mtime': out[0], 'birth': out[1]})
    return out


def load(res, source, reps):
    """Ventanas del protocolo con cajas, tiempo en marcha y paros; y contabilidad por intento."""
    win, att = [], []
    for c in ORDER:
        for r in reps:
            files = sorted(glob.glob(str(res / f'cell_{r}_{c}_a*.log')))
            for f in files:
                boxes, up, last, inc, abs_t = parse(f)
                a_idx = int(f.rsplit('_a', 1)[1].split('.')[0])
                first = [t for t, s in up if s][0]
                start = first + WARMUP
                end_use = last - 60 if inc else last
                k = 0
                while start + (k + 1) * WINDOW <= end_use:
                    a, b = start + k * WINDOW, start + (k + 1) * WINDOW
                    stops = sum(1 for t, s in up if a <= t < b and not s)
                    win.append({'source': source, 'config': c, 'rep': r, 'run': f'{source}{r}', 'attempt': a_idx, 'k': k,
                                'boxes': int(((boxes >= a) & (boxes < b)).sum()), 'on': on_time(up, a, b), 'stops': stops})
                    k += 1
                ev = [(t, s) for t, s in up if t >= start]
                downs = [ev[i + 1][0] - ev[i][0] for i in range(len(ev) - 1) if not ev[i][1] and ev[i + 1][1]]
                mtime, btime = file_times(source, f)
                att.append({'source': source, 'config': c, 'rep': r, 'attempt': a_idx, 'incident': inc is not None,
                            'first_run': first, 'last_event': last, 'birth': btime,
                            'mtime': mtime, 'boxes_total': len(boxes),
                            'boxes_after_warmup': int((boxes >= start).sum()), 'stop_durations': downs,
                            'n_stops_after_warmup': sum(1 for t, s in ev if not s), 'events': str(Path(f).with_suffix('.events.csv'))})
    return pd.DataFrame(win), pd.DataFrame(att)


def birth(path):
    try:
        out = os.popen(f"stat -c %W '{path}'").read().strip()
        return float(out)
    except ValueError:
        return np.nan


def full_accounting(att, res):
    """Tiempo de reloj por replica desde la primera MARCHA hasta el final, con reinicios de celda incluidos.

    Original: inicio del controlador ~ mtime - ultimo evento (intento sin incidente) o mtime - (ultimo evento + 60 s)
    (intento con incidente); la hora de creacion del intento siguiente marca su inicio. Resolucion ~1 s.
    """
    rows = []
    for (src, c, r), g in att.groupby(['source', 'config', 'rep']):
        g = g.sort_values('attempt')
        files = sorted(glob.glob(str(res[src] / f'cell_{r}_{c}_a*.log')))
        ctrl_start, wall_first, wall_end, restart = [], None, None, []
        for (_, row), f in zip(g.iterrows(), files):
            cs = row.mtime - (row.last_event + (60 if row.incident else 0))
            ctrl_start.append(cs)
        for i, (_, row) in enumerate(g.iterrows()):
            if i == 0:
                wall_first = ctrl_start[0] + row.first_run + WARMUP
            if row.incident and i + 1 < len(g):
                nxt = g.iloc[i + 1]
                resume = ctrl_start[i + 1] + nxt.first_run
                restart.append(resume - row.mtime)
        last = g.iloc[-1]
        wall_end = ctrl_start[-1] + last.last_event
        # cajas despues del calentamiento del primer intento, incluidas las de los intentos posteriores completos
        boxes = g.iloc[0].boxes_after_warmup + g.iloc[1:].boxes_total.sum()
        rows.append({'source': src, 'config': c, 'rep': r, 'attempts': len(g), 'incidents': int(g.incident.sum()),
                     'wall_s': wall_end - wall_first, 'boxes': boxes,
                     'rate_wall': boxes * 3600 / (wall_end - wall_first),
                     'restart_s_mean': np.mean(restart) if restart else np.nan,
                     'restart_s_list': ';'.join(f'{x:.0f}' for x in restart)})
    return pd.DataFrame(rows)


def main():
    sources = {'orig': ORIG}
    win, att = load(ORIG, 'orig', (1, 2, 3))
    R0 = {'orig': 323.9}
    if REV.exists() and glob.glob(str(REV / 'cell_1_*_a0.log')):
        sources['rev'] = REV
        w2, a2 = load(REV, 'rev', (1, 2, 3))
        win, att = pd.concat([win, w2]), pd.concat([att, a2])
        nom = []
        for c in ORDER:
            for f in glob.glob(str(REV / f'cell_0_{c}_a0.log')):
                boxes, up, last, _, _ = parse(f)
                first = [t for t, s in up if s][0]
                nom.append(((boxes >= first + WARMUP).sum()) * 3600 / (last - first - WARMUP))
        R0['rev'] = float(np.mean(nom)) if nom else 323.9
    if _NEW_TIMES and _TIMES is None:
        pd.DataFrame(_NEW_TIMES).to_csv(TIMES_CSV, index=False)
    win['rate'] = win.boxes * 3600 / WINDOW
    win['R0'] = win.source.map(R0)
    win.to_csv(OUT / 'c_ventanas.csv', index=False)

    # --- R4.8: perdida de ciclo por paro ---------------------------------------------------------
    win['excess'] = win.boxes - win.R0 / 3600 * win.on
    cycle = 3600 / R0['orig']
    theory_s = (STEPS ** 2).sum() / (2 * cycle)
    cyc_rows, B_LOSS = [], {}
    for scope in ['orig'] + (['rev', 'all'] if 'rev' in sources else []):
        ws = win if scope == 'all' else win[win.source == scope]
        groups = pd.factorize(ws.source + ws.run.astype(str) + ws.config)[0]
        fit = smf.ols('excess ~ 0 + stops', ws).fit(cov_type='cluster', cov_kwds={'groups': groups})
        fit2 = smf.ols('boxes ~ 0 + on + stops', ws).fit(cov_type='cluster', cov_kwds={'groups': groups})
        b, b_lo, b_hi = -fit.params['stops'], -fit.conf_int().loc['stops', 1], -fit.conf_int().loc['stops', 0]
        B_LOSS[scope] = b
        cyc_rows.append({'scope': scope, 'boxes_lost_per_stop': b, 'lo': b_lo, 'hi': b_hi,
                         'seconds_lost_per_stop': b * cycle, 'theory_seconds_lost_per_stop': theory_s,
                         'theory_boxes': theory_s / cycle, 'free_on_coef_boxes_per_h': fit2.params['on'] * 3600,
                         'free_stops_coef': fit2.params['stops'], 'n_windows': len(ws)})
    cyc = pd.DataFrame(cyc_rows)
    cyc.to_csv(OUT / 'c_perdida_ciclo.csv', index=False)

    # --- R4.7 y R4.8: descomposicion y L efectiva ------------------------------------------------
    rows = []
    for src in sources:
        for c in ORDER:
            w, a = win[(win.source == src) & (win.config == c)], att[(att.source == src) & (att.config == c)]
            T, on, stops = len(w) * WINDOW, w.on.sum(), w.stops.sum()
            durs = np.concatenate([np.array(x) for x in a.stop_durations if len(x)])
            mu = 1 / (MTTR + L_SIG)
            avA = availability(CONFIGS[c], LAM, mu)
            downA, freqA = mean_down_episode(CONFIGS[c], LAM, mu)

            def gap(Lx):
                d, _ = mean_down_episode(CONFIGS[c], LAM, 1 / (MTTR + Lx))
                return d - 0.5 - durs.mean()
            try:
                L_eff = optimize.brentq(gap, 0.01, 8.0)
            except ValueError:
                L_eff = np.nan
            r0, b = R0[src], B_LOSS[src]
            rows.append({'source': src, 'config': c, 'windows': len(w), 'rate_obs': w.rate.mean(),
                         'avail_obs': on / T, 'avail_obs_plus_detection': (on - 0.5 * stops) / T, 'avail_A': avA,
                         'stops_per_h_obs': stops * 3600 / T, 'stops_per_h_A': freqA * 3600,
                         'mean_stop_obs_s': durs.mean(), 'mean_down_A_minus_0.5_s': downA - 0.5,
                         'rate_per_avail_h': w.boxes.sum() * 3600 / on, 'R0': r0,
                         'pred_A': r0 * avA, 'pred_A_cycle_corrected': r0 * avA - b * freqA * 3600,
                         'err_A_pct': 100 * (r0 * avA - w.rate.mean()) / w.rate.mean(),
                         'err_A_cycle_pct': 100 * (r0 * avA - b * freqA * 3600 - w.rate.mean()) / w.rate.mean(),
                         'L_eff': L_eff, 'pred_A_Leff': r0 * availability(CONFIGS[c], LAM, 1 / (MTTR + L_eff)) if L_eff == L_eff else np.nan,
                         'pred_B': r0 * availability(CONFIGS[c], LAM, mu, True)})
    dec = pd.DataFrame(rows)
    dec.to_csv(OUT / 'c_descomposicion_tasa.csv', index=False)

    sens = []
    for Lx in (0.5, 1.0, 1.661, 2.0, 2.5, 3.0, 4.0):
        mu = 1 / (MTTR + Lx)
        for c in ORDER:
            sens.append({'L': Lx, 'config': c, 'pred_A': R0['orig'] * availability(CONFIGS[c], LAM, mu),
                         'pred_B': R0['orig'] * availability(CONFIGS[c], LAM, mu, True)})
    pd.DataFrame(sens).pivot(index='L', columns='config', values='pred_A').to_csv(OUT / 'c_sensibilidad_L_A.csv')
    pd.DataFrame(sens).pivot(index='L', columns='config', values='pred_B').to_csv(OUT / 'c_sensibilidad_L_B.csv')

    # --- R1.6 y R4.4: corrida como unidad --------------------------------------------------------
    acc = full_accounting(att, sources)
    acc.to_csv(OUT / 'c_contabilidad_completa.csv', index=False)
    runrows = []
    for scope, srcs in (('orig', ['orig']), ('rev', ['rev']), ('all', list(sources))):
        if not all(s in sources for s in srcs):
            continue
        for c in ORDER:
            w = win[(win.config == c) & win.source.isin(srcs)]
            rr = w.groupby('run').rate.mean().values
            wall = acc[(acc.config == c) & acc.source.isin(srcs)].rate_wall.values
            r0 = np.mean([R0[s] for s in srcs])
            pa = r0 * availability(CONFIGS[c], LAM, 1 / (MTTR + L_SIG))
            pb = r0 * availability(CONFIGS[c], LAM, 1 / (MTTR + L_SIG), True)
            n = len(rr)
            se = rr.std(ddof=1) / np.sqrt(n)
            tq = stats.t.ppf(0.975, n - 1)
            lo, hi = rr.mean() - tq * se, rr.mean() + tq * se
            p_b = stats.ttest_1samp(rr, pb).pvalue if pa != pb else np.nan
            p_a = stats.ttest_1samp(rr, pa).pvalue
            # ICC(1) por momentos (ANOVA de una via, corridas como grupos); robusto con pocos grupos
            g = w.groupby('run').rate
            k_bar = g.size().mean()
            msb = (g.size() * (g.mean() - w.rate.mean()) ** 2).sum() / (g.ngroups - 1)
            msw = ((w.rate - g.transform('mean')) ** 2).sum() / (len(w) - g.ngroups)
            icc = max(0.0, (msb - msw) / (msb + (k_bar - 1) * msw))
            n_eff = len(w) / (1 + (k_bar - 1) * icc)
            runrows.append({'scope': scope, 'config': c, 'runs': n, 'run_means': ';'.join(f'{x:.1f}' for x in rr),
                            'mean': rr.mean(), 't_lo': lo, 't_hi': hi, 'pred_A': pa, 'pred_B': pb,
                            'A_in_t': lo <= pa <= hi, 'B_in_t': lo <= pb <= hi, 'p_t_vs_A': p_a, 'p_t_vs_B': p_b,
                            'C3_run': (lo <= pa <= hi) or abs(pa - rr.mean()) / rr.mean() <= .15,
                            'C4_run': (not lo <= pb <= hi) and (lo <= pa <= hi) if pa != pb else np.nan,
                            'icc_run': icc, 'n_eff_windows': n_eff,
                            'wall_rate_mean': wall.mean(), 'err_A_wall_pct': 100 * (pa - wall.mean()) / wall.mean(),
                            'err_B_wall_pct': 100 * (pb - wall.mean()) / wall.mean()})
    runs = pd.DataFrame(runrows)
    runs.to_csv(OUT / 'c_corrida_como_unidad.csv', index=False)

    pd.set_option('display.width', 250, 'display.max_columns', None)
    print(cyc.round(3).to_string())
    print(dec.round(3).to_string())
    print(acc.round(1).to_string())
    print(runs.round(3).to_string())
    print('R0', R0)


if __name__ == '__main__':
    main()
