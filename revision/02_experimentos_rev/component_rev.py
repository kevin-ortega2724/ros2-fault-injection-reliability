"""Nodo ROS 2 de la revision: misma logica que ros2_pilot/component.py, con tres opciones adicionales.

--reliable  QoS Reliable en lugar de Best-Effort (E3-R).
--log       escribe en stderr cada recepcion: 'R <t_monotonic> <entrada> <seq> <aceptada>' (auditoria de mecanismo).
--period    periodo de la fuente (ya existia; aqui se usa 0.01 s para E3-100Hz).

La descarta por perdida ocurre antes del voto, igual que en el codigo congelado; con --log se registra como aceptada=0.
"""
import argparse
import random
import sys
import time

import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, ReliabilityPolicy
from std_msgs.msg import UInt64


class Component(Node):
    def __init__(self, a):
        super().__init__(a.name)
        rel = ReliabilityPolicy.RELIABLE if a.reliable else ReliabilityPolicy.BEST_EFFORT
        qos = QoSProfile(depth=5, reliability=rel)
        self.k, self.sink, self.last, self.votes = a.k, a.role == 'sink', 0, {}
        self.loss, self.logging = a.loss, a.log
        self.pub = None if self.sink else self.create_publisher(UInt64, f'/mtbf/out_{a.name}', qos)
        self.subs = [self.create_subscription(UInt64, f'/mtbf/out_{i}',
                                              lambda m, i=i: self.on_msg(m, i), qos)
                     for i in a.inputs if i]
        if self.logging:
            print(f'S {time.monotonic()}', file=sys.stderr, flush=True)
        if a.role == 'source':
            self.seq = 0
            self.create_timer(a.period, self.tick)

    def tick(self):
        self.seq += 1
        self.pub.publish(UInt64(data=self.seq))

    def on_msg(self, msg, source):
        dropped = bool(self.loss and random.random() < self.loss)
        if self.logging:
            print(f'R {time.monotonic():.4f} {source} {msg.data} {0 if dropped else 1}', file=sys.stderr, flush=True)
        if dropped:
            return
        seq = msg.data
        if seq <= self.last:
            return
        voters = self.votes.setdefault(seq, set())
        voters.add(source)
        if len(voters) < self.k:
            return
        self.last = seq
        self.votes = {s: v for s, v in self.votes.items() if s > seq}
        if self.sink:
            print(time.monotonic(), flush=True)
        else:
            self.pub.publish(msg)


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--name', required=True)
    p.add_argument('--role', choices=['source', 'relay', 'sink'], default='relay')
    p.add_argument('--inputs', default='')
    p.add_argument('--k', type=int, default=1)
    p.add_argument('--period', type=float, default=0.05)
    p.add_argument('--loss', type=float, default=0.0)
    p.add_argument('--reliable', action='store_true')
    p.add_argument('--log', action='store_true')
    a = p.parse_args()
    a.inputs = a.inputs.split(',')
    rclpy.init()
    rclpy.spin(Component(a))


if __name__ == '__main__':
    main()
