"""Estudios de senal de la revision (exploratorios, protocolo PROTOCOL_REV.md congelado antes de medir).

Misma inyeccion y mismo primer paso que experiments/ros2_studies/run_signal.py. Novedades:
  * tasas de falla por componente (estudio MM, tasas marginales igualadas);
  * beta distinto de 0.2 (estudio CC40);
  * fuente a 100 Hz o QoS Reliable (estudios HZ y REL);
  * registro de eventos del inyector (kill/spawn con reloj monotono) y de recepciones por entrada en cada
    nodo (estudio AUD), para reconstruir la linea de tiempo real y verificar el estado inicial;
  * memoria disponible, swap libre y carga del host al inicio de cada intento.
Uso: python3 run_rev.py [results_dir] [n_override] [tareas,separadas,por,coma]
"""
import csv
import json
import multiprocessing as mp
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parents[1] / 'ros2' / 'ros2_studies'
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(STUDIES))
from common import DEADLINE, GROUPS, LAM, LATENCY_FOR_LOGICAL, MTTR  # noqa: E402
from configs import SINK, SOURCE, failing, function_up  # noqa: E402
from predict_rev import CONFIGS_REV  # noqa: E402
from supervisor import System, calibrate_latency  # noqa: E402

COMPONENT = HERE / 'component_rev.py'
FIELDS = ['study', 'config', 'beta', 'loss', 'trial', 't0', 't_obs', 't_logical', 'kills', 'spawns', 'censored',
          'domain', 'mem_avail_mb', 'swap_free_mb', 'load1']
AUD = ['d_series', 'd_parallel', 'd_triangle', 'd_units', 'r2oo3', 'cen', 'd_dual']


def tasks():
    t = [dict(study='AUD', config=c, n=100, log=True) for c in AUD]
    t += [dict(study='MM', config=c, n=100, matched=True) for c in GROUPS]
    t += [dict(study='CC40', config=c, n=100, beta=0.4) for c in GROUPS]
    t += [dict(study='HZ', config=c, n=60, loss=0.3, period=0.01) for c in ('d_series', 'd_parallel', 'r2oo3')]
    t += [dict(study='REL', config=c, n=60, loss=0.3, reliable=True) for c in ('d_series', 'd_parallel', 'r2oo3')]
    defaults = dict(beta=0.0, loss=0.0, period=0.05, reliable=False, log=False, matched=False)
    return [{**defaults, **x} for x in t]


def task_name(t):
    return f"{t['study']}_{t['config']}"


def rates(task):
    """Tasa de falla por componente; MM iguala la tasa marginal de cada miembro con todo el grupo operativo."""
    names = failing(CONFIGS_REV[task['config']])
    lam = {n: LAM for n in names}
    if task['matched']:
        for g in GROUPS[task['config']]:
            for n in g:
                lam[n] = LAM * (1 + (len(g) - 1) * 0.2)
    return lam


def host():
    info = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        k, v = line.split(':')
        info[k] = int(v.split()[0]) // 1024
    return {'mem_avail_mb': info['MemAvailable'], 'swap_free_mb': info['SwapFree'], 'load1': os.getloadavg()[0]}


class RevSystem(System):
    def __init__(self, config_name, domain, task, logdir):
        super().__init__('d_series', domain)
        self.config = CONFIGS_REV[config_name]
        self.task, self.logdir = task, logdir

    def _cmd(self, name, role):
        comp = self.config.get(name)
        cmd = [sys.executable, str(COMPONENT), '--name', name, '--role', role,
               '--inputs', ','.join(comp.inputs) if comp else '', '--k', str(comp.k if comp else 1)]
        if role == 'source':
            cmd += ['--period', str(self.task['period'])]
        if role == 'relay' and self.task['loss']:
            cmd += ['--loss', str(self.task['loss'])]
        if self.task['reliable']:
            cmd.append('--reliable')
        if self.task['log'] and role != 'source':
            cmd.append('--log')
        return cmd

    def _popen(self, name, role, **kw):
        """El hijo hereda su copia del descriptor; el padre la cierra enseguida para no acumular archivos abiertos."""
        if not self.task['log'] or role == 'source':
            return subprocess.Popen(self._cmd(name, role), env=self.env, stderr=subprocess.DEVNULL,
                                    start_new_session=True, **kw)
        with open(self.logdir / f'{name}.log', 'a') as err:
            return subprocess.Popen(self._cmd(name, role), env=self.env, stderr=err, start_new_session=True, **kw)

    def spawn(self, name):
        self.procs[name] = self._popen(name, 'relay', stdout=subprocess.DEVNULL)

    def start(self):
        self.procs[SOURCE] = self._popen(SOURCE, 'source', stdout=subprocess.DEVNULL)
        sink = self._popen(SINK, 'sink', stdout=subprocess.PIPE, text=True)
        self.procs[SINK] = sink
        threading.Thread(target=self._read_sink, args=(sink,), daemon=True).start()
        for name in failing(self.config):
            self.spawn(name)


def run_trial(system, rng, lam, groups, beta, events, max_seconds=1800.0):
    """Identica a run_signal.run_trial salvo lam por componente y el registro de eventos."""
    names = failing(system.config)
    member = {n: g for g in groups for n in g}
    t0 = time.monotonic()
    events.writerow(['start', '', f'{t0:.4f}'])
    next_fail = {n: t0 + rng.exponential(1 / lam[n]) for n in names}
    next_spawn, up_at = {}, {}
    kills = spawns = 0
    t_logical = None

    def fail(name, now):
        nonlocal kills
        system.kill(name)
        events.writerow(['kill', name, f'{time.monotonic():.4f}'])
        kills += 1
        del next_fail[name]
        next_spawn[name] = now + rng.exponential(MTTR)

    while True:
        time.sleep(0.005)
        now = time.monotonic()
        for name, due in list(next_fail.items()):
            if name in next_fail and now >= due:
                if name in member and rng.random() < beta:
                    for other in member[name]:
                        if other in next_fail:
                            fail(other, now)
                else:
                    fail(name, now)
        for name, due in list(next_spawn.items()):
            if now >= due:
                system.spawn(name)
                events.writerow(['spawn', name, f'{time.monotonic():.4f}'])
                spawns += 1
                del next_spawn[name]
                up_at[name] = now + LATENCY_FOR_LOGICAL
        for name, due in list(up_at.items()):
            if now >= due:
                del up_at[name]
                next_fail[name] = now + rng.exponential(1 / lam[name])
        up = {n: n in next_fail for n in names}
        if t_logical is None and not function_up(system.config, up):
            t_logical = now - t0
        last = system.last_rx
        if now - last > DEADLINE:
            events.writerow(['end', '', f'{last:.4f}'])
            return {'t0': t0, 't_obs': max(last - t0, 0.0), 't_logical': t_logical, 'kills': kills, 'spawns': spawns,
                    'censored': False}
        if now - t0 > max_seconds:
            events.writerow(['censor', '', f'{now:.4f}'])
            return {'t0': t0, 't_obs': now - t0, 't_logical': t_logical, 'kills': kills, 'spawns': spawns,
                    'censored': True}


def restored_system(task, domain, incidents, logdir):
    for _ in range(4):
        system = RevSystem(task['config'], domain, task, logdir)
        system.start()
        if system.wait_healthy(timeout=90):
            return system, domain
        incidents.append({'domain': domain, 'time': time.strftime('%H:%M:%S')})
        system.stop()
        domain += 1
    raise RuntimeError('sin senal en cuatro dominios')


def worker(task, index, out, n_override):
    n = n_override or task['n']
    rng = np.random.default_rng(7000 + index)
    groups = GROUPS.get(task['config'], ()) if task['beta'] else ()
    lam = rates(task)
    name = task_name(task)
    logdir = out / 'logs' / name
    logdir.mkdir(parents=True, exist_ok=True)
    incidents = []
    system, domain = restored_system(task, 2 + 3 * index, incidents, logdir)
    try:
        with open(out / f'{name}.csv', 'w', newline='') as f, open(logdir / 'events.csv', 'w', newline='') as fe:
            w = csv.DictWriter(f, FIELDS)
            w.writeheader()
            ev = csv.writer(fe)
            ev.writerow(['event', 'name', 't'])
            for trial in range(n):
                h = host()
                ev.writerow(['trial', trial, ''])
                row = run_trial(system, rng, lam, groups, task['beta'], ev)
                w.writerow({'study': task['study'], 'config': task['config'], 'beta': task['beta'], 'loss': task['loss'],
                            'trial': trial, 'domain': domain, **row, **h})
                f.flush()
                fe.flush()
                system.respawn_missing()
                if not system.wait_healthy():
                    incidents.append({'domain': domain, 'after_trial': trial})
                    system.stop()
                    system, domain = restored_system(task, domain + 1, incidents, logdir)
    finally:
        system.stop()
        (out / f'{name}.incidents.json').write_text(json.dumps(incidents, indent=1))


def calibration(path):
    values, domain = [], 95
    while True:
        try:
            values.extend(calibrate_latency(domain=domain, n=20, seed=len(values)).tolist())
            Path(path).write_text(json.dumps(values))
        except RuntimeError:
            subprocess.run(['pkill', '-9', '-f', f'ROS_DOMAIN_ID={domain}'], check=False)
            domain = 96 if domain == 95 else 95


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'results'
    n_override = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    only = sys.argv[3].split(',') if len(sys.argv) > 3 else None
    out.mkdir(parents=True, exist_ok=True)
    calib = mp.Process(target=calibration, args=(out / 'latency.json',), daemon=True)
    calib.start()
    pending = [(i, t) for i, t in enumerate(tasks()) if not only or task_name(t) in only]
    running = {}
    log = open(out / 'run_rev.log', 'a')
    while pending or running:
        for i, p in list(running.items()):
            if not p.is_alive():
                print(time.strftime('%H:%M:%S'), 'fin', i, p.exitcode, json.dumps(host()), file=log, flush=True)
                del running[i]
        while pending and len(running) < 6:
            i, t = pending.pop(0)
            p = mp.Process(target=worker, args=(t, i, out, n_override))
            p.start()
            running[i] = p
            print(time.strftime('%H:%M:%S'), 'inicio', i, task_name(t), json.dumps(host()), file=log, flush=True)
        time.sleep(2)
    calib.terminate()
    calib.join()
    subprocess.run(['pkill', '-9', '-f', 'component_rev.py'])
    subprocess.run(['pkill', '-9', '-f', 'ros2_pilot/component.py'])
    print(time.strftime('%H:%M:%S'), 'terminado', file=log, flush=True)


if __name__ == '__main__':
    main()
