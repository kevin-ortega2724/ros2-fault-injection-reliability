"""Verificacion reproducible (el cribado original fue manual: lectura y comparacion de titulos y resumenes).
Cribado por palabras clave de los 972 registros OpenAlex (R1 menor 3; R2 archivo en Zenodo).

Reglas (sobre titulo + resumen, sin distinguir mayusculas):
  ROS      : \\bROS | Robot Operating System
  INY      : injection | crash
  MODELO   : Markov | CTMC | reliability model
Salida: cribado_ROS_INY.csv, cribado_ROS_MODELO.csv y cribado_resumen.json.
"""
import json
import re
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent
d = pd.read_csv(HERE / 'candidates.csv')
txt = d.title.fillna('') + ' ' + d.abstract.fillna('')
ros = txt.str.contains(r'\bROS|Robot Operating System', flags=re.I, regex=True)
iny = txt.str.contains(r'injection|crash', flags=re.I, regex=True)
mod = txt.str.contains(r'Markov|CTMC|reliability model', flags=re.I, regex=True)
cols = ['id', 'doi', 'title', 'year', 'venue', 'queries']
d[ros & iny][cols].to_csv(HERE / 'cribado_ROS_INY.csv', index=False)
d[ros & mod][cols].to_csv(HERE / 'cribado_ROS_MODELO.csv', index=False)
res = {'unique_records': len(d), 'ROS': int(ros.sum()), 'ROS_and_injection_or_crash': int((ros & iny).sum()),
       'ROS_and_reliability_model': int((ros & mod).sum()), 'all_three': int((ros & iny & mod).sum())}
(HERE / 'cribado_resumen.json').write_text(json.dumps(res, indent=1))
print(json.dumps(res, indent=1))
