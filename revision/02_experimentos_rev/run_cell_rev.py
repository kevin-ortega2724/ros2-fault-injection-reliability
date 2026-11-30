"""E1b-R: tres replicas nuevas de la celda (exploratorio, PROTOCOL_REV.md).

Igual que experiments/ros2_studies/run_cell.py salvo: semillas 8000 + 100*replica + indice, controlador
line_controller_rev.py (tiempo absoluto en cada linea), nodos instrumentados (component_rev.py --log,
recepciones por entrada), estado de cada proceso al declarar un incidente, registro de kill/spawn del inyector y registro de
los tiempos de arranque, incidente y parada de cada intento (para contar el tiempo completo de incidentes).
Uso: python3 run_cell_rev.py [results_dir] [escala_de_tiempo]
"""
import csv
import multiprocessing as mp
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
STUDIES = HERE.parents[1] / 'ros2' / 'ros2_studies'
sys.path.insert(0, str(STUDIES))
sys.path.insert(0, str(HERE))
from common import CELL_MINUTES, CONFIGS, LAM, MTTR, NOMINAL_MINUTES, ORDER, REPLICATES, WARMUP, WINDOW  # noqa: E402
from configs import SINK, failing  # noqa: E402
from run_cell import CELL, stop_group  # noqa: E402
from run_rev import RevSystem, host  # noqa: E402

TASK = dict(period=0.05, loss=0.0, reliable=False, log=True)

CONTROLLER = HERE / 'line_controller_rev.py'


def start_cell(config, domain, port, log):
    env = {**os.environ, 'ROS_DOMAIN_ID': str(domain), 'ROS_LOCALHOST_ONLY': '1'}
    cell = subprocess.Popen([str(CELL / 'headless_cell.sh'), str(domain), str(port)], cwd=CELL, env=env,
                            stdout=subprocess.PIPE, text=True, start_new_session=True)
    if cell.stdout.readline().strip() != 'READY':
        raise RuntimeError('la celda no arranco')
    topics = ','.join(f'/mtbf/out_{i}' for i in CONFIGS[config][SINK].inputs)
    ctrl = subprocess.Popen([sys.executable, str(CONTROLLER), '--heartbeat', topics], cwd=CELL, env=env,
                            stdout=log, stderr=log, start_new_session=True)
    return cell, ctrl


def inject(system, rng, seconds, faults, log, ev):
    names = failing(system.config)
    t0 = time.monotonic()
    next_fail = {n: t0 + rng.exponential(1 / LAM) for n in names} if faults else {}
    next_spawn = {}
    while time.monotonic() - t0 < seconds:
        time.sleep(0.005)
        now = time.monotonic()
        for name, due in list(next_fail.items()):
            if now >= due:
                system.kill(name)
                ev.writerow(['kill', name, f'{time.monotonic():.4f}'])
                del next_fail[name]
                next_spawn[name] = now + rng.exponential(MTTR)
        for name, due in list(next_spawn.items()):
            if now >= due:
                system.spawn(name)
                ev.writerow(['spawn', name, f'{time.monotonic():.4f}'])
                del next_spawn[name]
                next_fail[name] = now + 1.65 + rng.exponential(1 / LAM)
        if now - system.last_rx > 60:
            print(f'INCIDENTE {time.monotonic() - t0:.1f}', file=log, flush=True)
            ev.writerow(['incident', '', f'{time.monotonic():.4f}'])
            for n, p in system.procs.items():
                try:
                    st = [x for x in Path(f'/proc/{p.pid}/status').read_text().splitlines() if x.startswith('State')][0]
                except OSError:
                    st = 'gone'
                ev.writerow(['proc_state', n, f'{p.poll()};{st}'])
            return False
    return True


def run(config, name, index, phase, seed, minutes, faults, out):
    rng = np.random.default_rng(seed)
    remaining, attempt = minutes * 60 + WARMUP, 0
    while remaining > WINDOW:
        domain = 40 + 2 * index + 10 * attempt + (phase % 2)
        begin = time.monotonic()
        tag = f'cell_{phase}_{name}_a{attempt}'
        with open(out / f'{tag}.log', 'w') as log, open(out / f'{tag}.events.csv', 'w', newline='') as fe:
            ev = csv.writer(fe)
            ev.writerow(['event', 'name', 't'])
            ev.writerow(['attempt_begin', '', f'{begin:.4f}'])
            h = host()
            ev.writerow(['host', f"{h['mem_avail_mb']};{h['swap_free_mb']};{h['load1']:.2f}", f'{begin:.4f}'])
            cell, ctrl = start_cell(config, domain, 11400 + index + 20 * attempt, log)
            ev.writerow(['cell_ready', '', f'{time.monotonic():.4f}'])
            logdir = out / 'logs' / tag
            logdir.mkdir(parents=True, exist_ok=True)
            system = RevSystem(config, domain, TASK, logdir)
            system.start()
            try:
                if not system.wait_healthy(timeout=120):
                    print('INCIDENTE arranque', file=log, flush=True)
                    ok = False
                else:
                    ev.writerow(['healthy', '', f'{time.monotonic():.4f}'])
                    ok = inject(system, rng, remaining, faults, log, ev)
            finally:
                system.stop()
                stop_group(ctrl)
                stop_group(cell)
                ev.writerow(['attempt_end', '', f'{time.monotonic():.4f}'])
                fe.flush()
        if ok:
            return
        remaining -= time.monotonic() - begin
        remaining += WINDOW + WARMUP
        attempt += 1


def phase_all(phase, seed_base, minutes, faults, out):
    procs = [mp.Process(target=run, args=(c, c, i, phase, seed_base + i, minutes, faults, out)) for i, c in enumerate(ORDER)]
    for p in procs:
        p.start()
    for p in procs:
        p.join()
    return [p.exitcode for p in procs]


def main():
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / 'results_cell'
    scale = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0
    out.mkdir(parents=True, exist_ok=True)
    log = open(out / 'run_cell_rev.log', 'a')
    print(time.strftime('%H:%M:%S'), 'nominal', phase_all(0, 8000, NOMINAL_MINUTES * scale, False, out), host(), file=log, flush=True)
    for r in range(1, REPLICATES + 1):
        res = phase_all(r, 8000 + 100 * r, CELL_MINUTES * scale, True, out)
        print(time.strftime('%H:%M:%S'), 'replica', r, res, host(), file=log, flush=True)
    print(time.strftime('%H:%M:%S'), 'terminado', file=log, flush=True)


if __name__ == '__main__':
    main()
