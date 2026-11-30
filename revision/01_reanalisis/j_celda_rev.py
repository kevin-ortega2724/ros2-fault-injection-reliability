"""E1b-R: diagnostico de incidentes y retrasos de recuperacion medidos (R2.2, R4.3, R4.7, R1.M6).

Entrada: 02_experimentos_rev/results_cell (eventos por intento, registro del controlador con tiempo monotono absoluto,
registro por proceso con cada recepcion 'R t entrada seq aceptado' y cada arranque 'S t').

1. Emparejamientos: para cada arista (receptor <- entrada) y cada par de instancias (instancia del receptor x instancia de la
   entrada) que coexisten >= 5 s, se mira si el receptor recibio algo de esa entrada. Un par sin ninguna recepcion es un
   emparejamiento fallido (descubrimiento que nunca se completo), invisible para el rastreador logico del inyector.
2. Incidentes: aristas mudas al declarar el incidente (ambos extremos vivos, sin recepcion en los ultimos 10 s) y quien
   reinicio ultimo (receptor o entrada).
3. Recuperacion: para cada reanudacion de la senal en el monitor (primera recepcion tras un hueco > 0.5 s):
   ultimo spawn previo -> senal en el monitor (latencia del middleware en carga) y senal -> MARCHA del controlador.
   Para cada perdida: ultima recepcion -> PARO (retardo de deteccion).
Uso: python3 j_celda_rev.py [dir_results_cell]
"""
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
RC = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE.parent / '02_experimentos_rev' / 'results_cell'
OUT = HERE / 'resultados'
COEX, STALE, GAP = 5.0, 10.0, 0.5


def events(path):
    ev = pd.read_csv(path)
    ev = ev[ev.event.isin(['kill', 'spawn', 'healthy', 'incident', 'attempt_end', 'attempt_begin'])].copy()
    ev['t'] = ev.t.astype(float)
    return ev


def instances(ev, name, t_begin, t_end):
    """Intervalos de vida [inicio, fin] de un proceso segun kill/spawn del inyector."""
    out, start = [], t_begin
    for _, r in ev[ev.name == name].sort_values('t').iterrows():
        if r.event == 'kill':
            if start is not None:
                out.append((start, r.t))
            start = None
        elif r.event == 'spawn':
            start = r.t
    if start is not None:
        out.append((start, t_end))
    return out


def read_node(path, k):
    """Recepciones por entrada y tiempos en que el proceso publico (reconstruidos con su regla k-de-n)."""
    starts, rx, pub = [], defaultdict(list), []
    last, votes = 0, {}
    for line in path.read_text().splitlines():
        p = line.split()
        if not p:
            continue
        if p[0] == 'S':
            starts.append(float(p[1]))
            last, votes = 0, {}
        elif p[0] == 'R' and len(p) >= 5:
            t, src, seq, acc = float(p[1]), p[2], int(p[3]), p[4] == '1'
            rx[src].append(t)
            if not acc or seq <= last:
                continue
            v = votes.setdefault(seq, set())
            v.add(src)
            if len(v) >= k:
                last = seq
                votes = {q: w for q, w in votes.items() if q > seq}
                pub.append(t)
    return starts, {kk: np.array(v) for kk, v in rx.items()}, np.array(pub)


pairs_rows, inc_rows, rec_rows, att_rows = [], [], [], []
for evf in sorted(RC.glob('cell_*_a*.events.csv')):
    tag = evf.name.replace('.events.csv', '')
    _, phase, *cfg, att = tag.split('_')
    cfg = '_'.join(cfg)
    att = att[1:]
    ev = events(evf)
    get = lambda e: ev.loc[ev.event == e, 't'].min()
    t_h, t_end, t_inc = get('healthy'), get('attempt_end'), get('incident')
    if np.isnan(t_h):
        continue
    t_stop = t_inc if not np.isnan(t_inc) else t_end
    att_rows.append(dict(phase=int(phase), config=cfg, attempt=int(att), t_healthy=t_h, t_stop=t_stop,
                         t_begin=ev.loc[ev.event == 'attempt_begin', 't'].min(), incident=not np.isnan(t_inc)))
    logdir = RC / 'logs' / tag
    nodes = {f.stem: read_node(f, 2 if f.stem == 'v' else 1) for f in logdir.glob('*.log')}
    # --- 1. emparejamientos -------------------------------------------------------------------
    for recv, (starts, rx, _) in nodes.items():
        r_inst = instances(ev, recv, t_h, t_stop)
        for inp, times in rx.items():
            i_inst = instances(ev, inp, t_h, t_stop)
            for ra, rb in r_inst:
                for ia, ib in i_inst:
                    a, b = max(ra, ia), min(rb, ib)
                    if b - a < COEX:
                        continue
                    got = ((times >= a) & (times <= b)).sum()
                    first = times[(times >= a) & (times <= b)].min() - a if got else np.nan
                    who = 'receptor' if ra > ia else 'entrada'
                    ipub = nodes[inp][2] if inp in nodes else None
                    npub = int(((ipub >= a + 2) & (ipub <= b)).sum()) if ipub is not None else int(20 * (b - a - 2))
                    pairs_rows.append(dict(phase=int(phase), config=cfg, attempt=int(att), recv=recv, inp=inp,
                                           t_a=a, t_b=b, overlap_s=b - a, received=got > 0, input_published=npub,
                                           discovery_failure=(got == 0) and npub >= 20, first_rx_s=first, later_start=who,
                                           ends_at_incident=(not np.isnan(t_inc)) and b >= t_inc - 0.01))
    # --- 2. incidentes ----------------------------------------------------------------------
    if not np.isnan(t_inc):
        mon_last = nodes['mon'][1]
        last_mon = max(v.max() for v in mon_last.values())
        stale = []
        for recv, (starts, rx, _) in nodes.items():
            for inp, times in rx.items():
                if t_inc - times.max() > STALE:
                    stale.append(f'{inp}->{recv} ({t_inc - times.max():.0f} s)')
        unmatched = [r for r in pairs_rows if r['phase'] == int(phase) and r['config'] == cfg
                     and r['attempt'] == int(att) and r['discovery_failure'] and r['ends_at_incident']]
        inc_rows.append(dict(phase=int(phase), config=cfg, attempt=int(att), t_since_healthy_s=t_inc - t_h,
                             mon_silent_s=t_inc - last_mon, stale_edges='; '.join(stale),
                             unmatched_alive_pairs='; '.join(f"{r['inp']}->{r['recv']} ({r['later_start']} "
                                                             f"reinicio despues, {r['overlap_s']:.0f} s)"
                                                             for r in unmatched),
                             all_processes_alive=True))
    # --- 3. recuperacion --------------------------------------------------------------------
    ctrl = RC / f'{tag}.log'
    marcha, paro = [], []
    for line in ctrl.read_text().splitlines():
        m = re.match(r'(\d+\.\d+) (MARCHA|PARO) @(\d+\.\d+)$', line)
        if m:
            (marcha if m[2] == 'MARCHA' else paro).append(float(m[3]))
    mon = np.sort(np.concatenate(list(nodes['mon'][1].values())))
    mon = mon[(mon >= t_h) & (mon <= t_stop)]
    gaps = np.where(np.diff(mon) > GAP)[0]
    spawns = ev.loc[ev.event == 'spawn', 't'].values
    marcha, paro = np.array(marcha), np.array(paro)
    for j, g in enumerate(gaps):
        lost, back = mon[g], mon[g + 1]
        next_lost = mon[gaps[j + 1]] if j + 1 < len(gaps) else t_stop
        sp = spawns[(spawns < back) & (spawns > lost - 1)]
        nxt = marcha[(marcha >= back - 0.05) & (marcha <= next_lost + 0.6)]
        prv = paro[(paro >= lost) & (paro <= back + 1)]
        rec_rows.append(dict(phase=int(phase), config=cfg, attempt=int(att), lost=lost, back=back,
                             gap_s=back - lost,
                             spawn_to_signal_s=back - sp.max() if len(sp) else np.nan,
                             signal_to_marcha_s=nxt.min() - back if len(nxt) else np.nan,
                             loss_to_paro_s=prv.min() - lost if len(prv) else np.nan))

pairs = pd.DataFrame(pairs_rows)
inc = pd.DataFrame(inc_rows)
rec = pd.DataFrame(rec_rows)
pairs.to_csv(OUT / 'j_emparejamientos.csv', index=False)
pd.DataFrame(att_rows).to_csv(OUT / 'j_intentos.csv', index=False)
inc.to_csv(OUT / 'j_incidentes.csv', index=False)
rec.to_csv(OUT / 'j_recuperacion.csv', index=False)

pd.set_option('display.width', 250, 'display.max_colwidth', 200)
print('== emparejamientos fallidos (pares que coexisten >= 5 s sin ninguna recepcion)')
s = pairs.groupby('config').agg(pairs=('received', 'size'), unmatched=('received', lambda x: (~x).sum()),
                                discovery_failures=('discovery_failure', 'sum'))
s['df_per_1000'] = 1000 * s.discovery_failures / s.pairs
s.to_csv(OUT / 'j_emparejamientos_resumen.csv')
print(s)
print('fallas de descubrimiento por quien reinicio despues:\n', pairs[pairs.discovery_failure].later_start.value_counts())
print('por arista:\n', pairs[pairs.discovery_failure].groupby(['config', 'recv', 'inp']).size())
print('por fase:\n', pairs.groupby('phase').agg(n=('received','size'), df=('discovery_failure','sum')))
um = pairs[pairs.discovery_failure]
print('fallidos que terminan en incidente:', um.ends_at_incident.sum(), 'de', len(um))
print('tiempo a primera recepcion (s) en pares emparejados: mediana %.2f, p99 %.2f, max %.2f' %
      (pairs.first_rx_s.median(), pairs.first_rx_s.quantile(.99), pairs.first_rx_s.max()))
print('\n== incidentes')
print(inc.to_string())
print('\n== recuperacion (solo fase de fallas, huecos > 0.5 s)')
r = rec[rec.phase > 0]
print(r.groupby('config')[['gap_s', 'spawn_to_signal_s', 'signal_to_marcha_s', 'loss_to_paro_s']].median().round(3))
print('global: n=%d; spawn->senal mediana %.2f s (IQR %.2f-%.2f); senal->MARCHA mediana %.3f s (p95 %.3f); '
      'perdida->PARO mediana %.3f s; MARCHA sin emparejar %d' %
      (len(r), r.spawn_to_signal_s.median(), r.spawn_to_signal_s.quantile(.25), r.spawn_to_signal_s.quantile(.75),
       r.signal_to_marcha_s.median(), r.signal_to_marcha_s.quantile(.95), r.loss_to_paro_s.median(),
       r.signal_to_marcha_s.isna().sum()))
summ = r.groupby('config').agg(n=('gap_s', 'size'), spawn_to_signal_med=('spawn_to_signal_s', 'median'),
                               spawn_to_signal_mean=('spawn_to_signal_s', 'mean'),
                               signal_to_marcha_med=('signal_to_marcha_s', 'median'),
                               loss_to_paro_med=('loss_to_paro_s', 'median')).round(3)
summ.to_csv(OUT / 'j_recuperacion_resumen.csv')
print(summ)
