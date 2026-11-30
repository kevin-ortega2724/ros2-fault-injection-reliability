"""Procesos del sistema operativo por arquitectura frente a incidentes (exploratorio; R2).

Procesos de la arquitectura: un proceso por componente que falla, mas fuente y monitor (cada uno es un
participante DDS). La celda anade gzserver, robot_state_publisher y el controlador de linea (los spawners
terminan tras arrancar). Reinicios por hora en E1b: cada componente se reinicia una vez por ciclo de
falla-reparacion, 3600/(60 + 4 + L) por componente.
"""
import glob
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / 'ros2' / 'ros2_studies'))
from common import ORDER  # noqa: E402
from configs import CONFIGS, failing  # noqa: E402

RES = ROOT / 'ros2' / 'ros2_studies' / 'results'
acc = pd.read_csv(HERE / 'resultados' / 'c_contabilidad_completa.csv')
acc = acc[acc.source == 'orig']
rows = []
for c in ORDER:
    m = len(failing(CONFIGS[c]))
    links = sum(CONFIGS[c][n].is_link for n in failing(CONFIGS[c]))
    edges = sum(len(comp.inputs) for comp in CONFIGS[c].values())
    a = acc[acc.config == c]
    hours = a.wall_s.sum() / 3600
    rows.append({'config': c, 'failing_components': m, 'links': links, 'arch_processes': m + 2, 'cell_processes_total': m + 2 + 3,
                 'subscriptions_edges': edges, 'restarts_per_h_model': m * 3600 / (60 + 4 + 1.661),
                 'E1b_hours': hours, 'E1b_restarts_est': m * 3600 / (60 + 4 + 1.661) * hours,
                 'E1b_incidents': int(a.incidents.sum())})
t = pd.DataFrame(rows)
t['incidents_per_1000_restarts'] = 1000 * t.E1b_incidents / t.E1b_restarts_est
sig = {}
for f in glob.glob(str(RES / '*.incidents.json')):
    sig[Path(f).name] = len(json.loads(Path(f).read_text()))
rho, p = stats.spearmanr(t.arch_processes, t.E1b_incidents)
rho_e, p_e = stats.spearmanr(t.subscriptions_edges, t.E1b_incidents)
# Poisson: incidentes ~ exp(a + b*procesos) * reinicios (offset)
import statsmodels.api as sm  # noqa: E402
X = sm.add_constant(t.arch_processes.astype(float))
glm = sm.GLM(t.E1b_incidents, X, family=sm.families.Poisson(), offset=np.log(t.E1b_restarts_est)).fit()
t.to_csv(HERE / 'resultados' / 'f_procesos_incidentes.csv', index=False)
pd.set_option('display.width', 250, 'display.max_columns', None)
print(t.round(2).to_string())
print('Incidentes en estudios de senal (E1a, E2, E3):', sum(sig.values()), 'en', len(sig), 'tareas')
print(f'Spearman procesos-incidentes rho={rho:.2f} p={p:.2f}; aristas-incidentes rho={rho_e:.2f} p={p_e:.2f}')
print('Poisson con offset de reinicios: b =', round(glm.params.iloc[1], 3), 'IC95', glm.conf_int().iloc[1].round(3).tolist(), 'p =', round(glm.pvalues.iloc[1], 3))
print('Total reinicios E1b estimados', round(t.E1b_restarts_est.sum()), 'incidentes', t.E1b_incidents.sum(),
      '-> por 1000 reinicios', round(1000 * t.E1b_incidents.sum() / t.E1b_restarts_est.sum(), 2))
