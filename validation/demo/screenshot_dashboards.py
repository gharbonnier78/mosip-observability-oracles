#!/usr/bin/env python3
"""Screenshot every OAEF dashboard (and the replayed NIN-001 trace) from a running demo stack.

usage: python3 validation/demo/screenshot_dashboards.py [grafana_url] [out_dir] [--trace TRACE_ID] [--range 30m]
Logs in through the login form (user admin, password from GF_ADMIN_PASSWORD), opens each dashboard tagged 'oaef'
in kiosk mode over the last --range, waits for the panels to load and saves one full-page PNG per dashboard.
Requires: pip install playwright && playwright install chromium
"""
import argparse
import base64
import json
import re
import os
import pathlib
import time
import urllib.parse
import urllib.request

from playwright.sync_api import sync_playwright


def api(url, path, auth):
    req = urllib.request.Request(url + path, headers={'Authorization': 'Basic ' + base64.b64encode(auth.encode()).decode()})
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.load(r)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('grafana', nargs='?', default='http://localhost:3000')
    ap.add_argument('out', nargs='?', default='screenshots')
    ap.add_argument('--trace')
    ap.add_argument('--range', default='30m')
    a = ap.parse_args()
    pw_ = os.environ.get('GF_ADMIN_PASSWORD', 'change-me')
    out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
    dashboards = sorted(api(a.grafana, '/api/search?tag=oaef&type=dash-db', 'admin:' + pw_), key=lambda d: d['uid'])
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={'width': 1920, 'height': 1080}, device_scale_factor=1)
        page.goto(a.grafana + '/login')
        page.fill('input[name="user"]', 'admin')
        page.fill('input[name="password"]', pw_)
        page.click('button[type="submit"]')
        page.wait_for_load_state('networkidle')
        if '/login' in page.url:          # first login may ask to change the password: skip
            try:
                page.click('text=Skip', timeout=3000)
            except Exception:  # noqa: BLE001
                pass
        for d in dashboards:
            page.goto(f"{a.grafana}/d/{d['uid']}?orgId=1&from=now-{a.range}&to=now&kiosk")
            page.wait_for_load_state('networkidle')
            time.sleep(6)
            page.screenshot(path=str(out / f"{d['uid']}.png"), full_page=True)
            print('saved', d['uid'], d['title'])
        if a.trace:
            ds = [x for x in api(a.grafana, '/api/datasources', 'admin:' + pw_) if x['type'] == 'tempo']
            if ds:
                left = json.dumps({'datasource': ds[0]['uid'], 'queries': [{'refId': 'A', 'queryType': 'traceql', 'query': a.trace}],
                                   'range': {'from': f'now-{a.range}', 'to': 'now'}})
                page.goto(f"{a.grafana}/explore?orgId=1&left={urllib.request.quote(left)}")
                page.wait_for_load_state('networkidle')
                time.sleep(6)
                page.screenshot(path=str(out / 'trace-nin-001.png'), full_page=True)
                print('saved trace view')
        # drill-down: failed and slow transactions -> trace -> logs (synthetic sampled traces of the capacity emitter)
        auth = 'admin:' + pw_
        dss = api(a.grafana, '/api/datasources', auth)
        tempo = next((x for x in dss if x['type'] == 'tempo'), None)
        loki = next((x for x in dss if x['type'] == 'loki'), None)

        def explore(ds, query, name, query_type=None):
            q = {'refId': 'A', 'query' if ds['type'] == 'tempo' else 'expr': query}
            if query_type:
                q['queryType'] = query_type
            left = json.dumps({'datasource': ds['uid'], 'queries': [q], 'range': {'from': f'now-{a.range}', 'to': 'now'}})
            page.goto(f"{a.grafana}/explore?orgId=1&left={urllib.request.quote(left)}")
            page.wait_for_load_state('networkidle')
            time.sleep(6)
            page.screenshot(path=str(out / name), full_page=True)
            print('saved', name)

        if tempo:
            for q, name in (('{ status = error }', 'drill-1-failed-traces.png'), ('{ duration > 2s }', 'drill-2-slow-traces.png')):
                explore(tempo, q, name, 'traceql')
            try:   # take the first failed transaction of the authentication service from the trace table
                explore(tempo, '{ status = error && resource.service.name = "ida-auth" }', 'drill-0-failed-auth.png', 'traceql')
                link = page.locator('a').filter(has_text=re.compile(r'^[0-9a-f]{16,32}$')).first
                tid = link.inner_text(timeout=5000).strip()
                explore(tempo, tid, 'drill-3-failed-trace.png', 'traceql')
                if loki:
                    explore(loki, '{service_name="ida-auth"} | trace_id="%s"' % tid, 'drill-4-trace-logs.png')
                print('failed trace', tid)
            except Exception as exc:  # noqa: BLE001
                print('no failed trace found:', exc)
        browser.close()


if __name__ == '__main__':
    main()
