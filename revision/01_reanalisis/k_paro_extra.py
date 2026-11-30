"""E1b-R: tiempo en que el controlador estuvo detenido mientras el monitor recibia la senal (R4.7).
Intervalos del controlador [PARO, MARCHA] del registro con tiempo absoluto; intervalos sin senal del monitor
[ultima recepcion, primera recepcion tras hueco > 0.5 s] ampliados 0.1 s. Extra = detencion fuera de huecos del monitor,
asignado al hueco previo para ver si siguio a un reinicio del componente final."""
import re
from pathlib import Path
import numpy as np, pandas as pd
HERE = Path(__file__).resolve().parent
RC = HERE.parent / '02_experimentos_rev' / 'results_cell'
FIN = {'cen': ['a1', 'a2'], 'r2oo3': ['v'], 'd_series': ['p2'], 'd_parallel': ['p2'], 'd_triangle': ['p3'],
       'd_units': ['p1', 'p2', 'p3']}
rows, ep = [], []
for evf in sorted(RC.glob('cell_[1-9]_*_a*.events.csv')):
    tag = evf.name.replace('.events.csv', '')
    cfg = '_'.join(tag.split('_')[2:-1])
    ev = pd.read_csv(evf); ev = ev[ev.event.isin(['kill', 'spawn', 'healthy', 'incident', 'attempt_end'])]
    ev['t'] = ev.t.astype(float)
    th = ev.t[ev.event == 'healthy'].min()
    if np.isnan(th):
        continue
    ts = ev.t[ev.event == 'incident'].min()
    ts = ev.t[ev.event == 'attempt_end'].min() if np.isnan(ts) else ts
    ctl = []
    for line in (RC / f'{tag}.log').read_text().splitlines():
        m = re.match(r'(\d+\.\d+) (MARCHA|PARO) @(\d+\.\d+)$', line)
        if m:
            ctl.append((float(m[3]), m[2] == 'MARCHA'))
    down, start = [], None
    for t, up in ctl:
        if not up and start is None:
            start = t
        elif up and start is not None:
            down.append((start, t)); start = None
    if start is not None:
        down.append((start, ts))
    mon = []
    for f in (RC / 'logs' / tag).glob('mon.log'):
        mon = np.array(sorted(float(l.split()[1]) for l in f.read_text().splitlines() if l.startswith('R ')))
    mon = mon[(mon >= th) & (mon <= ts)]
    g = np.where(np.diff(mon) > 0.5)[0]
    gaps = [(mon[i], mon[i + 1] + 0.1) for i in g] + [(mon[-1], ts + 0.1)]
    spawns = ev[(ev.event == 'spawn') & ev.name.isin(FIN[cfg])].t.values
    extra = 0.0
    for a, b in down:
        a, b = max(a, th), min(b, ts)
        if b <= a:
            continue
        # tramo despues del ultimo hueco del monitor que solapa este paro
        cover = a
        for ga, gb in gaps:
            if ga < b and gb > cover and ga <= cover + 0.6:
                cover = max(cover, gb)
        e = max(0.0, b - cover)
        if e > 1.0:
            fin = bool(((spawns > a - 10) & (spawns < cover)).any())
            ep.append(dict(config=cfg, tag=tag, paro=a, signal_back=cover, marcha=b, extra_s=e, final_restarted=fin))
            extra += e
    rows.append(dict(config=cfg, tag=tag, time_s=ts - th, extra_s=extra))
d = pd.DataFrame(rows).groupby('config').sum(numeric_only=True)
e = pd.DataFrame(ep)
d['episodes'] = e.groupby('config').size()
d['episodes_after_final_restart'] = e.groupby('config').final_restarted.sum()
d['median_episode_s'] = e.groupby('config').extra_s.median()
d = d.fillna(0)
d['extra_pct'] = 100 * d.extra_s / d.time_s
print(d.round(2)); print('total', len(e), 'tras reinicio final', e.final_restarted.sum(), 'mediana %.1f s' % e.extra_s.median(),
                          'pct %.2f' % (100 * d.extra_s.sum() / d.time_s.sum()))
d.round(3).to_csv(HERE / 'resultados' / 'k_paro_extra_resumen.csv'); e.to_csv(HERE / 'resultados' / 'k_paro_extra_episodios.csv', index=False)
