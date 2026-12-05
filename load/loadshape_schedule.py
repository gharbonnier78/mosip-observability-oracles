#!/usr/bin/env python3
"""Turn a load shape (load/shapes.yaml) into an open-model schedule for the load generator.

usage: python3 load/loadshape_schedule.py SHAPE REFERENCE_RPS [--format jmeter|k6|events] [--ramp-s 60]

  jmeter  schedule for the JMeter Open Model Thread Group (5.5 or later; use 5.6.x): rate(..) random_arrivals(..) ...
  k6      'stages' of a ramping-arrival-rate scenario (JSON)
  events  the phase timeline (start offset, phase, target rate) to emit as oaef.load.phase.started events (EV-21)
Every phase change is ramped over --ramp-s seconds so that a step does not become a burst.
"""
import argparse
import json
import pathlib

import yaml


def phases(shape):
    out = []
    for p in shape:
        if 'repeat' in p:
            r = p['repeat']
            f = r['from']
            while f <= r['to'] + 1e-9:
                out.append({'name': r['name'].format(pct=round(f * 100)), 'rate': round(f, 4), 'min': r['min']})
                f += r['step']
        else:
            out.append(p)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('shape'); ap.add_argument('reference_rps', type=float)
    ap.add_argument('--format', default='jmeter', choices=['jmeter', 'k6', 'events'])
    ap.add_argument('--ramp-s', type=int, default=60)
    a = ap.parse_args()
    shapes = yaml.safe_load((pathlib.Path(__file__).parent / 'shapes.yaml').read_text())['shapes']
    ph = phases(shapes[a.shape])
    if a.format == 'jmeter':
        parts, prev = [f'/* {a.shape} at reference {a.reference_rps:g}/s */', 'rate(0/sec)'], 0.0
        for p in ph:
            r = p['rate'] * a.reference_rps
            parts += [f'random_arrivals({a.ramp_s} sec)', f'rate({r:.2f}/sec)',
                      f'random_arrivals({p["min"] * 60 - a.ramp_s} sec)', f'rate({r:.2f}/sec)', f'/* {p["name"]} */']
            prev = r
        parts += [f'random_arrivals({a.ramp_s} sec)', 'rate(0/sec)']
        print(' '.join(parts))
    elif a.format == 'k6':
        stages = []
        for p in ph:
            r = round(p['rate'] * a.reference_rps)
            stages += [{'target': r, 'duration': f'{a.ramp_s}s'}, {'target': r, 'duration': f'{p["min"] * 60 - a.ramp_s}s'}]
        print(json.dumps({'executor': 'ramping-arrival-rate', 'startRate': 0, 'timeUnit': '1s', 'stages': stages}, indent=1))
    else:
        t = 0
        for p in ph:
            print(json.dumps({'offset_s': t, 'event': 'oaef.load.phase.started', 'oaef.load.phase': p['name'],
                              'oaef.load.target_rps': round(p['rate'] * a.reference_rps, 2)}))
            t += p['min'] * 60


if __name__ == '__main__':
    main()
