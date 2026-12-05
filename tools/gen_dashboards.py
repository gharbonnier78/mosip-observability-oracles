#!/usr/bin/env python3
"""Generate the Grafana dashboards of observability/dashboards/ from observability/catalogue/dashboards.yaml.

usage: python3 tools/gen_dashboards.py [--check]

  (no option)  write one JSON per dashboard with target 'grafana'
  --check      exit 1 if a generated file differs from what is committed (for CI)

The dashboards use data-source variables (ds_prom, ds_logs) so they work with any Prometheus-compatible metrics
backend and any Loki data source, whatever their UIDs (Codespaces LGTM image, Mimir, Grafana Cloud).
Requires PyYAML.
"""
import json
import pathlib
import sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
SPEC = ROOT / 'observability' / 'catalogue' / 'dashboards.yaml'
OUT = ROOT / 'observability' / 'dashboards'

PROM = {'type': 'prometheus', 'uid': '${ds_prom}'}
LOGS = {'type': 'loki', 'uid': '${ds_logs}'}


def query_var(name, label, metric_label, multi=True, default_all=True):
    return {
        'name': name, 'label': label, 'type': 'query', 'datasource': PROM,
        'query': {'query': f'label_values(oaef_red_calls_total, {metric_label})', 'refId': f'{name}-var'},
        'definition': f'label_values(oaef_red_calls_total, {metric_label})',
        'refresh': 2, 'includeAll': True, 'multi': multi, 'allValue': '.*', 'sort': 1,
        'current': {'selected': True, 'text': ['All'], 'value': ['$__all']} if default_all else {},
    }


VARIABLES = {
    'env': lambda: query_var('env', 'Environment', 'deployment_environment_name'),
    'site': lambda: query_var('site', 'Site', 'cloud_region'),
    'flow': lambda: query_var('flow', 'Flow', 'oaef_flow'),
    'objective': lambda: {
        'name': 'objective', 'label': 'Latency objective (s)', 'type': 'custom',
        'query': '0.5,1,2,5', 'current': {'selected': True, 'text': '1', 'value': '1'},
        'options': [{'selected': v == '1', 'text': v, 'value': v} for v in ['0.5', '1', '2', '5']],
        'description': 'Must equal a bucket bound of oaef.red.duration',
    },
}


def thresholds(panel):
    if 'thresholds' in panel:          # higher is worse: green -> orange -> red
        warn, crit = panel['thresholds']
        steps = [{'color': 'green', 'value': None}, {'color': 'orange', 'value': warn}, {'color': 'red', 'value': crit}]
    elif 'thresholds_desc' in panel:   # higher is better: red -> orange -> green
        good, warn = panel['thresholds_desc']
        steps = [{'color': 'red', 'value': None}, {'color': 'orange', 'value': warn}, {'color': 'green', 'value': good}]
    else:
        steps = [{'color': 'green', 'value': None}]
    return {'mode': 'absolute', 'steps': steps}


def build_panel(pid, p, sel, grid):
    targets = []
    for i, t in enumerate(p.get('targets', [])):
        expr = t['expr'].replace('$sel', sel)
        tgt = {'refId': chr(65 + i), 'datasource': PROM, 'expr': expr, 'legendFormat': t.get('legend', '__auto')}
        if t.get('instant'):
            tgt.update({'instant': True, 'range': False, 'format': 'table' if p['type'] == 'table' else 'time_series'})
        targets.append(tgt)
    sig = ', '.join(p.get('signals', []))
    panel = {
        'id': pid, 'type': p['type'], 'title': p['title'], 'gridPos': grid, 'datasource': PROM, 'targets': targets,
        'description': f"Signals: {sig}" + ('' if p.get('demo') else ' — no data in the Codespaces demo'),
        'fieldConfig': {'defaults': {'unit': p.get('unit', 'short'), 'thresholds': thresholds(p)}, 'overrides': []},
    }
    if p['type'] == 'stat':
        panel['options'] = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False},
                            'colorMode': 'value', 'graphMode': 'area', 'textMode': 'auto', 'justifyMode': 'auto'}
    elif p['type'] == 'bargauge':
        panel['options'] = {'reduceOptions': {'calcs': ['lastNotNull'], 'fields': '', 'values': False},
                            'displayMode': 'gradient', 'orientation': 'horizontal', 'showUnfilled': True}
    elif p['type'] == 'timeseries':
        panel['fieldConfig']['defaults']['custom'] = {'drawStyle': 'line', 'lineWidth': 1, 'fillOpacity': 10,
                                                      'showPoints': 'never', 'spanNulls': True}
        if 'thresholds' in p or 'thresholds_desc' in p:
            panel['fieldConfig']['defaults']['custom']['thresholdsStyle'] = {'mode': 'line'}
        panel['options'] = {'legend': {'displayMode': 'list', 'placement': 'bottom', 'showLegend': True},
                            'tooltip': {'mode': 'multi', 'sort': 'desc'}}
    elif p['type'] == 'table':
        panel['options'] = {'showHeader': True}
        panel['transformations'] = [{'id': 'organize', 'options': {'excludeByName': {'Time': True}}}]
    return panel


def build_dashboard(d, sel):
    uid = 'oaef-' + d['id'].lower()
    panels, x, y, row_h, pid = [], 0, 0, 0, 1
    intro = (f"**{d['id']} — {d['title']}**  \n{d['purpose']}  \n*Audience:* {d['audience']}.  "
             f"Source: `observability/catalogue/dashboards.yaml` (generated, do not edit by hand).")
    panels.append({'id': pid, 'type': 'text', 'title': '', 'gridPos': {'h': 3, 'w': 24, 'x': 0, 'y': 0},
                   'options': {'mode': 'markdown', 'content': intro}})
    y = 3
    for p in d['panels']:
        pid += 1
        w, h = p.get('w', 12), p.get('h', 8 if p['type'] != 'stat' else 5)
        if x + w > 24:
            x, y, row_h = 0, y + row_h, 0
        panels.append(build_panel(pid, p, sel, {'h': h, 'w': w, 'x': x, 'y': y}))
        x, row_h = x + w, max(row_h, h)
    variables = [
        {'name': 'ds_prom', 'label': 'Metrics', 'type': 'datasource', 'query': 'prometheus', 'current': {}, 'hide': 0},
        {'name': 'ds_logs', 'label': 'Logs', 'type': 'datasource', 'query': 'loki', 'current': {}, 'hide': 0},
    ] + [VARIABLES[v]() for v in d.get('variables', [])]
    annotations = [{'builtIn': 1, 'datasource': {'type': 'grafana', 'uid': '-- Grafana --'}, 'enable': True,
                    'hide': True, 'iconColor': 'rgba(0, 211, 255, 1)', 'name': 'Annotations & Alerts', 'type': 'dashboard'}]
    if d.get('annotations') == 'load_phases':
        annotations.append({'name': 'Load phases (EV-21)', 'datasource': LOGS, 'enable': True, 'iconColor': 'orange',
                            'expr': '{service_name="oaef-loadgen"} | event_name="oaef.load.phase.started"',
                            'textFormat': '{{oaef_load_phase}} target {{oaef_load_target_rps}} rps',
                            'titleFormat': 'load phase'})
    return {
        'uid': uid, 'title': f"OAEF · {d['id']} {d['title']}", 'tags': ['oaef', 'capacity', d['id'].lower()],
        'editable': True, 'schemaVersion': 39, 'version': 1, 'timezone': 'browser', 'graphTooltip': 1,
        'time': {'from': 'now-1h', 'to': 'now'}, 'refresh': '30s',
        'templating': {'list': variables}, 'annotations': {'list': annotations}, 'panels': panels,
    }


def main():
    spec = yaml.safe_load(SPEC.read_text(encoding='utf-8'))
    sel = spec['defaults']['sel']
    OUT.mkdir(parents=True, exist_ok=True)
    check, stale = '--check' in sys.argv, []
    for d in spec['dashboards']:
        if d.get('target') != 'grafana':
            continue
        path = OUT / f"oaef-{d['id'].lower()}.json"
        text = json.dumps(build_dashboard(d, sel), indent=2, ensure_ascii=False) + '\n'
        if check:
            if not path.exists() or path.read_text(encoding='utf-8') != text:
                stale.append(path.name)
        else:
            path.write_text(text, encoding='utf-8')
            print('wrote', path.relative_to(ROOT))
    if check and stale:
        sys.exit('stale dashboards (run tools/gen_dashboards.py): ' + ', '.join(stale))


if __name__ == '__main__':
    main()
