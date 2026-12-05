#!/usr/bin/env python3
"""Lint the OAEF catalogue (observability/catalogue) — run locally or in CI.

usage: python3 tools/check_catalogue.py

Checks
  1. every catalogue file parses (YAML)
  2. identifiers are unique per file and every reference (probe -> signal, control -> check, panel -> signal,
     report -> source, alert -> signal) points to an existing identifier
  3. every PromQL expression of the dashboards and rule files parses (needs `pip install promql-parser`; skipped with a
     warning otherwise). Grafana variables are replaced by neutral values before parsing.
  4. the generated dashboards are up to date (tools/gen_dashboards.py --check)
  5. optional publication check (WP0-SEC-09): if OAEF_DENYLIST points to a PRIVATE file with one term per line
     (customer, supplier, product or site names, internal figures), no catalogue file may contain any of them.
Exit code 1 on any error.
"""
import os
import pathlib
import re
import subprocess
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
CAT = ROOT / 'observability' / 'catalogue'
errors, warnings = [], []


def load(name):
    try:
        return yaml.safe_load((CAT / name).read_text(encoding='utf-8'))
    except Exception as exc:  # noqa: BLE001 - report every parse error
        errors.append(f'{name}: YAML error: {exc}')
        return {}


signals, probes, siem = load('signals.yaml'), load('probes.yaml'), load('siem-events.yaml')
monitors, seg, dash = load('synthetic-monitors.yaml'), load('segregation.yaml'), load('dashboards.yaml')
reports, rules = load('reports.yaml'), load('alerts/oaef-rules.yaml')


def ids(items, where):
    out = [i['id'] for i in items or []]
    dup = {x for x in out if out.count(x) > 1}
    if dup:
        errors.append(f'{where}: duplicate ids {sorted(dup)}')
    return set(out)


known = set()
for section in ('metrics', 'traces', 'logs', 'events', 'audit'):
    known |= ids(signals.get(section), f'signals.yaml/{section}')
known |= ids(probes.get('probes'), 'probes.yaml')
known |= ids(siem.get('events'), 'siem-events.yaml')
known |= ids(monitors.get('monitors'), 'synthetic-monitors.yaml')
known |= ids(seg.get('controls'), 'segregation.yaml/controls') | ids(seg.get('checks'), 'segregation.yaml/checks')
known |= ids(seg.get('data_classes'), 'segregation.yaml/data_classes')
known |= ids(dash.get('dashboards'), 'dashboards.yaml') | ids(reports.get('reports'), 'reports.yaml')


def ref(where, values):
    for v in values or []:
        if v not in known:
            errors.append(f'{where}: unknown reference {v}')


for m in signals.get('metrics', []):
    ref(f"signals.yaml/{m['id']}.probe", [m['probe']])
for p in probes.get('probes', []):
    ref(f"probes.yaml/{p['id']}.signals", p.get('signals'))
for c in seg.get('controls', []):
    ref(f"segregation.yaml/{c['id']}.verified_by", c.get('verified_by'))
for d in dash.get('dashboards', []):
    for p in d.get('panels', []):
        ref(f"dashboards.yaml/{d['id']}/{p['title']}", p.get('signals'))
for r in reports.get('reports', []):
    ref(f"reports.yaml/{r['id']}.sources", r.get('sources'))
alert_ids = []
for g in rules.get('groups', []):
    for r in g.get('rules', []):
        if 'alert' in r:
            alert_ids.append(r['labels']['oaef_id'])
            ref(f"oaef-rules.yaml/{r['alert']}", r['labels'].get('oaef_signals', '').split())
if len(alert_ids) != len(set(alert_ids)):
    errors.append('oaef-rules.yaml: duplicate oaef_id')

# ---------------------------------------------------------------- PromQL
try:
    import promql_parser  # type: ignore
except ImportError:
    promql_parser = None
    warnings.append('promql-parser not installed: PromQL syntax not checked (pip install promql-parser)')

SUBST = {'$__rate_interval': '5m', '$__range': '1h', '$env': '.*', '$site': '.*', '$flow': '.*', '$objective': '1'}


def promql(where, expr):
    if not promql_parser:
        return
    for k, v in SUBST.items():
        expr = expr.replace(k, v)
    try:
        promql_parser.parse(expr)
    except Exception as exc:  # noqa: BLE001
        errors.append(f'{where}: PromQL does not parse: {exc}\n    {expr[:160]}')


sel = (dash.get('defaults') or {}).get('sel', '')
n_expr = 0
for d in dash.get('dashboards', []):
    for p in d.get('panels', []):
        for t in p.get('targets', []):
            promql(f"dashboards.yaml/{d['id']}/{p['title']}", t['expr'].replace('$sel', sel))
            n_expr += 1
for g in rules.get('groups', []):
    for r in g.get('rules', []):
        promql(f"oaef-rules.yaml/{r.get('alert') or r.get('record')}", r['expr'])
        n_expr += 1

# ---------------------------------------------------------------- generated dashboards
res = subprocess.run([sys.executable, str(ROOT / 'tools' / 'gen_dashboards.py'), '--check'], capture_output=True, text=True)
if res.returncode:
    errors.append(res.stderr.strip() or res.stdout.strip())

# ---------------------------------------------------------------- publication check
deny = os.environ.get('OAEF_DENYLIST')
if deny:
    terms = [t.strip() for t in pathlib.Path(deny).read_text(encoding='utf-8').splitlines() if t.strip() and not t.startswith('#')]
    files = list(CAT.rglob('*.yaml')) + list((ROOT / 'observability' / 'dashboards').glob('*.json'))
    for f in files:
        text = f.read_text(encoding='utf-8')
        for t in terms:
            if re.search(re.escape(t), text, re.IGNORECASE):
                errors.append(f'{f.relative_to(ROOT)}: contains a deny-listed term (publication check)')
else:
    warnings.append('OAEF_DENYLIST not set: publication check skipped')

print(f'identifiers: {len(known)}  expressions: {n_expr}  alerts: {len(alert_ids)}')
for w in warnings:
    print('WARN ', w)
for e in errors:
    print('ERROR', e)
print('RESULT:', 'FAIL' if errors else 'PASS')
sys.exit(1 if errors else 0)
