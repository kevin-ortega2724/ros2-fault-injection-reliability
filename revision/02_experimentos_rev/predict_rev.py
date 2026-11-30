"""CTMC generalizada para la revision.

Generaliza ros2_pilot/predict.py: tasas de falla y reparacion por componente (lam[i], mu[i]), grupos de causa
comun con beta arbitrario, disponibilidad estacionaria de la cadena completa (tambien con causa comun) y
la arquitectura adicional d_dual. Con tasas iguales reproduce exactamente predict.py (ver test al final).
"""
import itertools
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
PILOT = HERE.parents[1] / 'ros2' / 'ros2_pilot'
sys.path.insert(0, str(PILOT))
from configs import CONFIGS, Comp, failing, function_up  # noqa: E402


def _c(*inputs, k=1, link=False):
    return Comp(tuple(inputs), k, link)


# Arquitectura adicional (R1.2, R3): dos sensores, dos enlaces de campo compartidos, dos controladores
# redundantes, dos enlaces de mando y un actuador; 9 componentes que fallan, 512 estados.
CONFIGS_REV = {**CONFIGS,
               'd_dual': {'s1': _c('src'), 's2': _c('src'),
                          'ls1': _c('s1', link=True), 'ls2': _c('s2', link=True),
                          'cA': _c('ls1', 'ls2'), 'cB': _c('ls1', 'ls2'),
                          'lA': _c('cA', link=True), 'lB': _c('cB', link=True),
                          'act': _c('lA', 'lB'), 'mon': _c('act')}}


def ok_fn(config, names, series):
    links = {n for n in names if config[n].is_link}

    def ok(state):
        up = dict(zip(names, state))
        if series:
            if not all(up[n] for n in links):
                return False
            up = {n: True if n in links else v for n, v in up.items()}
        return function_up(config, up)
    return ok


def _as_dict(x, names):
    return dict(x) if isinstance(x, dict) else {n: float(x) for n in names}


def transitions(state, names, lam, mu, groups=(), beta=0.0):
    """Tasas que salen de un estado; igual que predict._rates pero con lam y mu por componente."""
    member = {n: g for g in groups for n in g}
    out = []
    for j, n in enumerate(names):
        if not state[j]:
            out.append((state[:j] + (True,) + state[j + 1:], mu[n]))
        elif n in member and beta:
            out.append((state[:j] + (False,) + state[j + 1:], (1 - beta) * lam[n]))
            out.append((tuple(False if m in member[n] else s for m, s in zip(names, state)), beta * lam[n]))
        else:
            out.append((state[:j] + (False,) + state[j + 1:], lam[n]))
    return out


def full_generator(config, lam, mu, groups=(), beta=0.0):
    names = failing(config)
    lam, mu = _as_dict(lam, names), _as_dict(mu, names)
    states = list(itertools.product((True, False), repeat=len(names)))
    index = {s: i for i, s in enumerate(states)}
    Q = np.zeros((len(states), len(states)))
    for s, i in index.items():
        for t, r in transitions(s, names, lam, mu, groups, beta):
            if t != s:
                Q[i, index[t]] += r
                Q[i, i] -= r
    return Q, states, names


def mfpt(config, lam, mu, series=False, groups=(), beta=0.0, return_all=False):
    Q, states, names = full_generator(config, lam, mu, groups, beta)
    ok = ok_fn(config, names, series)
    U = [i for i, s in enumerate(states) if ok(s)]
    T = Q[np.ix_(U, U)]
    h = np.linalg.solve(-T, np.ones(len(U)))
    start = U.index(states.index(tuple([True] * len(names))))
    return (float(h[start]), T, start) if return_all else float(h[start])


def fpt_moments(config, lam, mu, series=False, groups=(), beta=0.0):
    """Media y desviacion tipica del primer paso (para potencia y pruebas de la media)."""
    m, T, start = mfpt(config, lam, mu, series, groups, beta, return_all=True)
    N = np.linalg.inv(-T)
    h1 = N @ np.ones(len(T))
    h2 = 2 * N @ h1
    return float(h1[start]), float(np.sqrt(h2[start] - h1[start] ** 2))


def stationary(config, lam, mu, groups=(), beta=0.0):
    Q, states, names = full_generator(config, lam, mu, groups, beta)
    A = np.vstack([Q.T, np.ones(len(states))])
    b = np.zeros(len(states) + 1)
    b[-1] = 1
    pi = np.linalg.lstsq(A, b, rcond=None)[0]
    return pi, states, names


def availability(config, lam, mu, series=False, groups=(), beta=0.0):
    pi, states, names = stationary(config, lam, mu, groups, beta)
    ok = ok_fn(config, names, series)
    return float(sum(p for p, s in zip(pi, states) if ok(s)))


def mean_down_episode(config, lam, mu, series=False, groups=(), beta=0.0):
    """Duracion media de un episodio sin funcion en regimen estacionario: (1-Av)/frecuencia de caidas."""
    Q, states, names = full_generator(config, lam, mu, groups, beta)
    pi, _, _ = stationary(config, lam, mu, groups, beta)
    ok = np.array([ok_fn(config, names, series)(s) for s in states])
    freq = sum(pi[i] * Q[i, j] for i in np.where(ok)[0] for j in np.where(~ok)[0])
    return float((1 - pi[ok].sum()) / freq), float(freq)


if __name__ == '__main__':
    import predict as P0
    lam, mu = 1 / 60, 1 / (4 + 1.661)
    for c in CONFIGS:
        for s in (False, True):
            assert abs(mfpt(CONFIGS[c], lam, mu, s) - P0.mfpt(CONFIGS[c], lam, mu, s)) < 1e-6
            assert abs(availability(CONFIGS[c], lam, mu, s) - P0.availability(CONFIGS[c], lam, mu, s)) < 1e-6
    groups = {'d_parallel': (('la', 'lb'),), 'r2oo3': (('c1', 'c2', 'c3'),),
              'cen': (('s1', 's2'), ('a1', 'a2')), 'd_units': (('p1', 'p2', 'p3'),)}
    for c, g in groups.items():
        assert abs(mfpt(CONFIGS[c], lam, mu, groups=g, beta=0.2) - P0.mfpt(CONFIGS[c], lam, mu, groups=g, beta=0.2)) < 1e-6
    print('OK: predict_rev reproduce predict.py')
    d = CONFIGS_REV['d_dual']
    print('d_dual A', round(mfpt(d, lam, mu), 2), 'B', round(mfpt(d, lam, mu, True), 2),
          'Av A', round(availability(d, lam, mu), 4), 'Av B', round(availability(d, lam, mu, True), 4))
