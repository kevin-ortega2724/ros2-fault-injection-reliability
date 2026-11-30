"""Búsqueda reproducible en OpenAlex: guarda consultas, conteos y candidatos con resumen para el cribado."""
import csv
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUERIES = {
    'Q1': '"fault injection" AND ("ROS 2" OR ROS2 OR "Robot Operating System")',
    'Q2': '("ROS 2" OR ROS2 OR "Robot Operating System") AND (dependability OR resilience OR "fault tolerance" OR reliability) AND (crash OR "node failure" OR "process failure")',
    'Q3': '("Markov" OR CTMC OR "reliability model") AND "fault injection" AND (validation OR validated) AND (redundancy OR architecture)',
    'Q4': '("work cell" OR "manufacturing cell" OR "robotic cell") AND (reliability OR availability) AND ("fault injection" OR "failure injection")',
    'Q5': '("ROS 2" OR ROS2) AND (availability OR MTBF OR MTTF OR "first passage") AND (model OR Markov)',
    'Q6': '("common cause" OR "correlated failures") AND "fault injection" AND redundancy',
}
FROM = '2014-01-01'


def text(idx):
    if not idx:
        return ''
    pos = [(p, w) for w, ps in idx.items() for p in ps]
    return ' '.join(w for _, w in sorted(pos))


def fetch(query):
    """Una sola página de 200 por relevancia: la API sin clave tiene un presupuesto diario compartido."""
    url = ('https://api.openalex.org/works?per-page=200&filter=from_publication_date:' + FROM +
           '&search=' + urllib.parse.quote(query))
    d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'literature-search/1.0'}), timeout=60))
    time.sleep(1)
    return d['meta']['count'], d['results']


seen, counts = {}, {}
for q, s in QUERIES.items():
    total, res = fetch(s)
    counts[q] = {'query': s, 'total': total, 'retrieved': len(res)}
    print(q, total, len(res), flush=True)
    for w in res:
        r = seen.setdefault(w['id'], {'id': w['id'], 'doi': w.get('doi') or '', 'title': w.get('title') or '', 'year': w.get('publication_year'),
                                      'venue': ((w.get('primary_location') or {}).get('source') or {}).get('display_name', ''), 'type': w.get('type'),
                                      'oa_url': (w.get('open_access') or {}).get('oa_url') or '', 'cited': w.get('cited_by_count'),
                                      'abstract': text(w.get('abstract_inverted_index')), 'queries': ''})
        r['queries'] = (r['queries'] + ' ' + q).strip()
(HERE / 'search_log.json').write_text(json.dumps({'date': time.strftime('%Y-%m-%d'), 'from': FROM, 'counts': counts, 'unique': len(seen)}, indent=1))
with open(HERE / 'candidates.csv', 'w', newline='') as f:
    w = csv.DictWriter(f, list(next(iter(seen.values()))))
    w.writeheader()
    w.writerows(seen.values())
print('únicos', len(seen))
