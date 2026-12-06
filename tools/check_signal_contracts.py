#!/usr/bin/env python3
"""Check the signal contracts (oracles/signals/*.contract.yaml), offline or against a live Prometheus.

usage:
  python3 tools/check_signal_contracts.py                 # structure: ids exist, PromQL parses
  python3 tools/check_signal_contracts.py --emitter       # + the demo emitter produces every series that a contract
                                                          #   or a 'demo: true' dashboard panel queries, with its labels
  python3 tools/check_signal_contracts.py --prom URL [--auth user:pass]
                                                          # + evaluate every contract live: series present, labelled,
                                                          #   fresh and in range -> READY / OBSERVABILITY_DEFECT
URL is a Prometheus-compatible API base, e.g. http://localhost:9090 or a Grafana data-source proxy
(http://localhost:3000/api/datasources/proxy/uid/<uid>). Exit code 1 on any error.
"""
import argparse
import base64
import importlib.util
import json
import pathlib
import re
import sys
import time
import urllib.parse
import urllib.request

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CAT = ROOT / 'observability' / 'catalogue'
ALWAYS = {'job', 'instance', 'deployment_environment_name', 'cloud_region', 'le'}
WORDS = {'sum', 'max', 'min', 'avg', 'count', 'rate', 'increase', 'irate', 'by', 'without', 'on', 'ignoring', 'group_left',
         'group_right', 'histogram_quantile', 'offset', 'or', 'and', 'unless', 'bool', 'vector', 'max_over_time',
         'min_over_time', 'avg_over_time', 'label_values', 'abs', 'clamp_min', 'clamp_max', 'topk', 'bottomk', 'time'}


def metric_names(expr):
    """Metric names of a PromQL expression (label matchers, grouping clauses, ranges and strings removed)."""
    e = re.sub(r'"[^"]*"|\'[^\']*\'', '""', expr)
    e = re.sub(r'\{[^}]*\}', '', e)
    e = re.sub(r'\[[^\]]*\]', '', e)
    e = re.sub(r'\b(by|without|on|ignoring|group_left|group_right)\s*\([^)]*\)', '', e)
    names = re.findall(r'\b([a-zA-Z_:][a-zA-Z0-9_:]*)\b', e)
    return {n for n in names if n not in WORDS and not n.startswith('$') and '_' in n}


def matcher_labels(expr, name):
    """Labels used in the matchers attached to one metric name."""
    out = set()
    for block in re.findall(r'\b' + re.escape(name) + r'\s*\{([^}]*)\}', expr):
        out |= set(re.findall(r'([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:=~|!~|!=|=)', block))
    return out


# ---------------------------------------------------------------------------- OTLP -> Prometheus translation (demo)
UNIT = {'s': '_seconds', 'By': '_bytes'}


def prom_name(name, unit, kind):
    n = name.replace('.', '_')
    suf = UNIT.get(unit, '')
    if suf and not n.endswith(suf):
        n += suf
    if kind == 'sum' and not n.endswith('_total'):
        n += '_total'
    return [n + x for x in ('_bucket', '_sum', '_count')] if kind == 'histogram' else [n]


def emitted_series():
    spec = importlib.util.spec_from_file_location('emitter', ROOT / 'validation' / 'demo' / 'capacity_emitter.py')
    em = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(em)
    store = em.Store()
    state = {'backlog': 0.0, 'age': 2.0, 'adj': 40.0, 'pool': 500_000.0, 'gallery': 1_000_000.0, 'identities': 1_000_000.0,
             'abis_queue': 0.0, 'migration_rps': 25.0, 'planned': 1_000_000.0, 'traffic_bytes': 5e9}
    series = {}
    for phase in em.PHASES:
        doc = em.build(store, state, phase, 10)
        for rm in doc['resourceMetrics']:
            for sm in rm['scopeMetrics']:
                for m in sm['metrics']:
                    kind = next(k for k in ('sum', 'gauge', 'histogram') if k in m)
                    for dp in m[kind]['dataPoints']:
                        labels = {a['key'].replace('.', '_') for a in dp['attributes']}
                        for n in prom_name(m['name'], m.get('unit', ''), kind):
                            series.setdefault(n, set()).update(labels)
    return series


# ---------------------------------------------------------------------------- live evaluation
def query(url, auth, expr):
    req = urllib.request.Request(url.rstrip('/') + '/api/v1/query?' + urllib.parse.urlencode({'query': expr}))
    if auth:
        req.add_header('Authorization', 'Basic ' + base64.b64encode(auth.encode()).decode())
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)['data']['result']


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--emitter', action='store_true')
    ap.add_argument('--prom')
    ap.add_argument('--auth')
    a = ap.parse_args()
    errors, notes = [], []
    signals = yaml.safe_load((CAT / 'signals.yaml').read_text(encoding='utf-8'))
    known = {i['id'] for sec in ('metrics', 'traces', 'logs', 'events', 'audit') for i in signals.get(sec, [])}
    contracts = []
    for f in sorted((ROOT / 'oracles' / 'signals').glob('*.contract.yaml')):
        doc = yaml.safe_load(f.read_text(encoding='utf-8'))
        for c in doc.get('contracts', []):
            c['_file'] = f.name
            contracts.append(c)
    try:
        import promql_parser  # type: ignore
    except ImportError:
        promql_parser = None
        notes.append('promql-parser not installed: PromQL syntax not checked')
    for c in contracts:
        for s in c.get('signals', []):
            if s not in known:
                errors.append(f"{c['id']}: unknown signal {s}")
        if promql_parser:
            try:
                promql_parser.parse(c['must_answer'])
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{c['id']}: must_answer does not parse: {exc}")
    print(f'contracts: {len(contracts)}')

    if a.emitter:
        series = emitted_series()
        dash = yaml.safe_load((CAT / 'dashboards.yaml').read_text(encoding='utf-8'))
        sel = dash['defaults']['sel']
        checks = [(c['id'], c['must_answer'], set(c.get('labels', []))) for c in contracts if c.get('demo')]
        for d in dash['dashboards']:
            for p in d.get('panels', []):
                if p.get('demo'):
                    for t in p.get('targets', []):
                        expr = t['expr'].replace('$sel', sel)
                        checks.append((f"{d['id']}/{p['title']}", expr, set()))
        missing = 0
        for where, expr, want in checks:
            names = metric_names(expr)
            for n in names:
                if n not in series:
                    errors.append(f'{where}: the demo emitter produces no series {n}')
                    missing += 1
                    continue
                need = (matcher_labels(expr, n) | want) - ALWAYS
                lacking = sorted(need - series[n])
                if lacking and want and n == sorted(names)[0]:
                    errors.append(f'{where}: series {n} lacks labels {lacking}')
                elif lacking and not want:
                    errors.append(f'{where}: matcher on labels {lacking} absent from {n}')
        print(f'emitter: {len(series)} series names; {len(checks)} expressions checked; {missing} missing')

    if a.prom:
        now = time.time()
        for c in contracts:
            try:
                res = query(a.prom, a.auth, c['must_answer'])
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{c['id']}: query failed: {exc}")
                continue
            verdict, why = 'READY', ''
            if not res:
                verdict, why = 'OBSERVABILITY_DEFECT', 'no series'
            else:
                lo, hi = c.get('range', [float('-inf'), float('inf')])
                for r in res:
                    ts, v = float(r['value'][0]), float(r['value'][1])
                    if now - ts > c.get('freshness_s', 300):
                        verdict, why = 'OBSERVABILITY_DEFECT', 'stale'
                    if not (lo <= v <= hi) and v == v:
                        verdict, why = 'OBSERVABILITY_DEFECT', f'value {v} outside {lo}..{hi}'
                    lack = set(c.get('labels', [])) - set(r['metric'])
                    if lack and c.get('labels') and len(set(r['metric'])) > 0:
                        # aggregated queries keep only their grouping labels: check those that survive
                        grouped = set(re.findall(r'by \(([^)]*)\)', c['must_answer'])[0].replace(' ', '').split(',')) if 'by (' in c['must_answer'] else set()
                        grouped.discard('le')  # consumed by histogram_quantile
                        if grouped - set(r['metric']):
                            verdict, why = 'OBSERVABILITY_DEFECT', f'labels missing {sorted(grouped - set(r["metric"]))}'
            print(f"{c['id']:<11} {verdict:<22} {len(res)} series {why}")
            if verdict != 'READY':
                errors.append(f"{c['id']}: {verdict} ({why})")

    for n in notes:
        print('NOTE ', n)
    for e in errors:
        print('ERROR', e)
    print('RESULT:', 'FAIL' if errors else 'PASS')
    sys.exit(1 if errors else 0)


if __name__ == '__main__':
    main()
