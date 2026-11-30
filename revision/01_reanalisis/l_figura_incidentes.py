"""E1b-R: linea de tiempo de cada corrida con fallas de descubrimiento e incidentes (R2.2).

Una fila por corrida (arquitectura x replica). Gris: celda operando (de 'healthy' al final o al incidente);
huecos: reinicio de la celda. Naranja: pares de instancias con falla de descubrimiento (emisor publicando, receptor
vivo, sin ninguna recepcion), apilados si coinciden. Marca oscura: incidente (60 s sin senal, tramo previo oscuro).
Entrada: resultados/j_intentos.csv y j_emparejamientos.csv (de j_celda_rev.py).
Salida: 04_manuscrito/revisado/figures/e1br_incidents.{pdf,png}
"""
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

HERE = Path(__file__).resolve().parent
RES = HERE / 'resultados'
FIG = HERE / 'resultados' / 'figures'
ORDER = ['d_series', 'd_parallel', 'd_triangle', 'd_units', 'r2oo3', 'cen']
OPER, DISC, INK, MUTED = '#d9d9d9', '#e0561c', '#222222', '#666666'

att = pd.read_csv(RES / 'j_intentos.csv')
att = att[att.phase > 0]
pairs = pd.read_csv(RES / 'j_emparejamientos.csv')
pairs = pairs[(pairs.phase > 0) & pairs.discovery_failure]

plt.rcParams.update({'font.size': 9, 'axes.spines.top': False, 'axes.spines.right': False})
fig, ax = plt.subplots(figsize=(7.2, 6.0))
rows, y = [], 0
for cfg in ORDER:
    for rep in (1, 2, 3):
        a = att[(att.config == cfg) & (att.phase == rep)].sort_values('attempt')
        if a.empty:
            continue
        t0 = a.t_healthy.min()
        m = lambda t: (t - t0) / 60
        for _, r in a.iterrows():
            ax.barh(y, m(r.t_stop) - m(r.t_healthy), left=m(r.t_healthy), height=0.62, color=OPER, lw=0)
            if r.incident:
                ax.barh(y, 1.0, left=m(r.t_stop) - 1.0, height=0.62, color=INK, lw=0)
                ax.plot(m(r.t_stop), y, marker='X', ms=8, color=INK, mec='white', mew=1.0, zorder=5)
        p = pairs[(pairs.config == cfg) & (pairs.phase == rep)].sort_values('t_a')
        lanes = []  # apila fallas que se solapan en carriles finos dentro de la fila
        for _, q in p.iterrows():
            for i, end in enumerate(lanes):
                if q.t_a >= end:
                    lanes[i] = q.t_b
                    break
            else:
                i = len(lanes)
                lanes.append(q.t_b)
            ax.barh(y - 0.22 + 0.15 * (i % 4), m(q.t_b) - m(q.t_a), left=m(q.t_a), height=0.12, color=DISC, lw=0)
        n_inc, n_df = int(a.incident.sum()), len(p)
        ax.text(1.01, y, f'{n_inc} incid. · {n_df} disc. failure' + ('' if n_df == 1 else 's'), transform=ax.get_yaxis_transform(), va='center',
                fontsize=8, color=INK if n_inc else MUTED)
        rows.append((y, f'{cfg}  R{rep}'))
        y += 1
    y += 0.6
ax.set_yticks([r[0] for r in rows], [r[1] for r in rows], fontfamily='monospace', fontsize=8)
ax.invert_yaxis()
ax.set_xlabel('Minutes since the cell was ready (replicate)')
ax.set_xlim(0, None)
ax.grid(axis='x', color='#eeeeee', lw=0.8)
ax.set_axisbelow(True)
ax.tick_params(axis='y', length=0)
ax.legend(handles=[Patch(color=OPER, label='Cell running (gaps = cell restart)'),
                   Patch(color=DISC, label='Discovery failure (sender publishing, receiver alive, nothing received)'),
                   Line2D([], [], marker='X', ls='', color=INK, mec='white', ms=8, label='Incident (60 s without signal, dark segment)')],
          loc='upper center', bbox_to_anchor=(0.5, -0.09), ncol=1, frameon=False, fontsize=8)
fig.tight_layout()
FIG.mkdir(parents=True, exist_ok=True)
for ext in ('pdf', 'png'):
    fig.savefig(FIG / f'e1br_incidents.{ext}', dpi=200, bbox_inches='tight')
print(FIG / 'e1br_incidents.png')
