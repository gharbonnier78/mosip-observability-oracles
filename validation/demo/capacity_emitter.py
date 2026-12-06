#!/usr/bin/env python3
"""Synthetic capacity-run telemetry for the OAEF dashboards demo (no MOSIP needed, synthetic values only).

Simulates a step-load run on a bench: warm-up, plateaus at 10 / 20 / 30 / 50 / 70 / 90 % of an assumed bench capacity,
a stress step at 110 %, then cool-down, with real and synthetic-monitor background traffic, a growing gallery (migration),
and the capacity-model, segregation and synthetic-monitor signals of observability/catalogue/signals.yaml.
The platform layers (virtualisation, OS, Kubernetes, database waits, cache, edge appliances, object store, portals,
backup) each have a demo envelope: smooth below it, a cliff at it (storage IOPS, cache memory, firewall sessions),
plus scripted incidents: a drive lost at step-50, a pool member down and a backup at step-70, a VM migration and a
DDoS false positive at stress-110.
Every number is a DEMO value: none describes a real deployment.

usage: python3 validation/demo/capacity_emitter.py [endpoint] [--minutes 20] [--interval 10] [--dry-run file.json]

  endpoint   OTLP/HTTP base URL, default http://localhost:4318 (OTEL_EXPORTER_OTLP_HEADERS honoured, as replay_nin001.py)
  --dry-run  build one batch and write it to a file instead of sending (offline check)
Only the Python standard library is used.
"""
import argparse
import json
import math
import os
import random
import sys
import time
import urllib.parse
import urllib.request

RNG = random.Random(20261205)
RUN_ID = 'cap-demo-' + time.strftime('%Y%m%d-%H%M%S')
ENV, SITE = 'perf-demo', 'dc1'
BOUNDS = [0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10]           # seconds (objective variable: 0.5, 1, 2, 5)
CAPACITY_RPS = 400.0                                            # demo bench capacity (all flows)
FLOWS = {  # flow: (share of test load, service, base latency s)
    'auth.otp': (0.35, 'ida-auth', 0.12), 'auth.demo': (0.15, 'ida-auth', 0.08), 'auth.bio': (0.20, 'ida-auth', 0.25),
    'ekyc': (0.10, 'ida-auth', 0.20), 'esignet.login': (0.05, 'esignet', 0.30), 'portal.read': (0.08, 'portal', 0.15),
    'enrol.upload': (0.04, 'regproc-pkr', 0.40), 'backoffice.search': (0.03, 'backoffice', 0.20),
}
PHASES = [('warm-up', 0.05), ('plateau-10', 0.10), ('plateau-20', 0.20), ('plateau-30', 0.30), ('step-50', 0.50),
          ('step-70', 0.70), ('step-90', 0.90), ('stress-110', 1.10), ('cool-down', 0.05)]
TIERS = {'ida-auth': 380.0, 'keymanager': 700.0, 'database': 520.0, 'regproc': 18.0, 'esignet': 60.0, 'portal': 80.0}
CHECKS = [f'SEG-CHK-{i:02d}' for i in range(1, 13)]
PLATFORM_EVENTS = {  # phase -> events of the platform layers (catalogue EV-50 to EV-54)
    'step-50': [('oaef.objectstore.heal.started', {'oaef.objectstore.reason': 'drive-lost', 'oaef.objectstore.objects': 60000})],
    'step-70': [('oaef.backup.job.started', {'oaef.backup.job': 'db-full', 'oaef.backup.target': 'dedup'})],
    'step-90': [('oaef.backup.job.finished', {'oaef.backup.job': 'db-full', 'oaef.backup.status': 'success'})],
    'stress-110': [('oaef.virt.vm.migrated', {'oaef.vm': 'app-07', 'oaef.vhost.from': 'host-07', 'oaef.vhost.to': 'host-03',
                                              'oaef.virt.reason': 'load-balancing'})],
}
MONITORS = {'SYN-01': 0.08, 'SYN-02': 2.5, 'SYN-03': 0.30, 'SYN-04': 0.20, 'SYN-05': 0.6, 'SYN-06': 0.4}


def attrs(d):
    return [{'key': k, 'value': {'intValue': str(v)} if isinstance(v, int) and not isinstance(v, bool)
             else {'doubleValue': v} if isinstance(v, float) else {'stringValue': str(v)}} for k, v in d.items()]


def norm_cdf(x):
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def lognormal_buckets(n, median, sigma=0.35):
    """Expected cumulative-free bucket counts of n samples ~ lognormal(median, sigma) over BOUNDS (+Inf last)."""
    if n <= 0:
        return [0] * (len(BOUNDS) + 1), 0.0
    cdf = [norm_cdf((math.log(b) - math.log(median)) / sigma) for b in BOUNDS] + [1.0]
    counts, prev, acc = [], 0.0, 0
    for i, c in enumerate(cdf):
        k = round(n * c) - acc if i < len(cdf) - 1 else n - acc
        k = max(k, 0)
        counts.append(k)
        acc += k
        prev = c
    return counts, n * median * math.exp(sigma ** 2 / 2)


class Store:
    """Cumulative state per series (counters and histograms keep growing, as OTLP cumulative temporality requires)."""

    def __init__(self):
        self.start = time.time_ns()
        self.sums, self.hists = {}, {}

    def add(self, key, value):
        self.sums[key] = self.sums.get(key, 0.0) + value
        return self.sums[key]

    def hist(self, key, counts, total):
        c, s = self.hists.get(key, ([0] * (len(BOUNDS) + 1), 0.0))
        c = [a + b for a, b in zip(c, counts)]
        self.hists[key] = (c, s + total)
        return self.hists[key]


class Batch:
    def __init__(self, store):
        self.store, self.now, self.res = store, str(time.time_ns()), {}

    def _metric(self, service, name, unit, kind):
        metrics = self.res.setdefault(service, {})
        if name not in metrics:
            body = {'dataPoints': []}
            if kind == 'sum':
                body.update({'aggregationTemporality': 2, 'isMonotonic': True})
            elif kind == 'histogram':
                body['aggregationTemporality'] = 2
            metrics[name] = {'name': name, 'unit': unit, kind: body}
        return metrics[name][kind]['dataPoints']

    def gauge(self, service, name, unit, labels, value):
        self._metric(service, name, unit, 'gauge').append(
            {'attributes': attrs(labels), 'timeUnixNano': self.now, 'asDouble': float(value)})

    def counter(self, service, name, unit, labels, increment):
        total = self.store.add((service, name, tuple(sorted(labels.items()))), max(increment, 0.0))
        self._metric(service, name, unit, 'sum').append(
            {'attributes': attrs(labels), 'startTimeUnixNano': str(self.store.start), 'timeUnixNano': self.now,
             'asDouble': round(total, 3)})

    def histogram(self, service, name, labels, n, median, sigma=0.35):
        counts, total = lognormal_buckets(int(round(n)), median, sigma)
        c, s = self.store.hist((service, name, tuple(sorted(labels.items()))), counts, total)
        self._metric(service, name, 's', 'histogram').append(
            {'attributes': attrs(labels), 'startTimeUnixNano': str(self.store.start), 'timeUnixNano': self.now,
             'count': str(sum(c)), 'sum': round(s, 3), 'bucketCounts': [str(x) for x in c], 'explicitBounds': BOUNDS})

    def payload(self):
        return {'resourceMetrics': [
            {'resource': {'attributes': attrs({'service.name': svc, 'service.namespace': 'oaef-demo',
                                                'service.instance.id': svc + '-0'})},
             'scopeMetrics': [{'scope': {'name': 'oaef-capacity-demo'}, 'metrics': list(m.values())}]}
            for svc, m in self.res.items()]}


def queueing(u):
    """Latency multiplier of a loaded resource (M/M/1-like, capped)."""
    return 1 + (u / (1 - u) if u < 0.97 else 30.0)


def phase_at(elapsed, duration):
    slot = duration / len(PHASES)
    i = min(int(elapsed // slot), len(PHASES) - 1)
    return i, PHASES[i]


def build(store, state, phase, dt):
    b = Batch(store)
    base = {'deployment.environment.name': ENV, 'cloud.region': SITE}
    name, level = phase
    target = CAPACITY_RPS * level
    real_total, monitor_total = 20.0, 0.2

    # ---------------------------------------------------------------- utilisation of the tiers
    test_rate = {f: target * share for f, (share, _, _) in FLOWS.items()}
    real_rate = {f: real_total * share for f, (share, _, _) in FLOWS.items()}
    auth = sum(test_rate[f] + real_rate[f] for f in FLOWS if f.startswith('auth') or f == 'ekyc')
    demand = {'ida-auth': auth, 'keymanager': 2 * auth, 'database': auth + test_rate['backoffice.search'] * 3,
              'regproc': test_rate['enrol.upload'] + real_rate['enrol.upload'] + state['migration_rps'] * 0.1,
              'esignet': test_rate['esignet.login'] + real_rate['esignet.login'],
              'portal': test_rate['portal.read'] + real_rate['portal.read']}
    util = {t: min(demand[t] / cap, 0.99) for t, cap in TIERS.items()}
    hsm_ops = {'sign': auth, 'decrypt': auth, 'encrypt': test_rate['ekyc'] + real_rate['ekyc']}
    hsm_util = min(sum(hsm_ops.values()) / 1200.0, 0.99)
    tier_of = {'ida-auth': 'ida-auth', 'esignet': 'esignet', 'portal': 'portal', 'regproc-pkr': 'regproc', 'backoffice': 'database'}

    # ---------------------------------------------------------------- RED per flow and class (span metrics)
    for flow, (_, svc, base_lat) in FLOWS.items():
        u = max(util[tier_of[svc]], util['database'] * 0.8, hsm_util * 0.9 if svc == 'ida-auth' else 0)
        lat = min(base_lat * queueing(u), 9.0)
        err = min(0.001 + max(0.0, u - 0.9) * 2, 0.5)
        state.setdefault('flowstats', {})[flow] = (svc, lat, err, u_db_for(util), hsm_util)
        for cls, rate in (('test', test_rate[flow]), ('real', real_rate[flow]),
                          ('synthetic_monitor', monitor_total / len(FLOWS))):
            n = rate * dt
            labels = dict(base, **{'span.name': f'{flow} server', 'span.kind': 'SPAN_KIND_SERVER',
                                   'oaef.flow': flow, 'oaef.traffic.class': cls})
            b.counter(svc, 'oaef.red.calls', '{call}', dict(labels, **{'status.code': 'STATUS_CODE_OK'}), n * (1 - err))
            b.counter(svc, 'oaef.red.calls', '{call}', dict(labels, **{'status.code': 'STATUS_CODE_ERROR'}), n * err)
            b.histogram(svc, 'oaef.red.duration', labels, n, lat)
        km = dict(base, **{'span.name': 'keymanager decrypt', 'span.kind': 'SPAN_KIND_SERVER', 'oaef.flow': flow,
                           'oaef.traffic.class': 'test'})
        if svc == 'ida-auth':
            b.histogram('keymanager', 'oaef.red.duration', km, test_rate[flow] * dt, 0.004 * queueing(hsm_util))
        # model prediction (slightly different capacity, to show a model error)
        b.gauge('oaef-capacity-model', 'oaef.capacity_model.predicted_p99', 's', dict(base, **{'oaef.flow': flow}),
                min(base_lat * 2.2 * queueing(min(u * 0.92, 0.99)), 15.0))
        b.gauge('oaef-capacity-model', 'oaef.slo.objective_ratio', '', dict(base, **{'oaef.flow': flow}), 0.99)
        # generator
        sent_ratio = 1.0 if level < 1.0 else 0.97
        g = dict(base, **{'oaef.flow': flow, 'oaef.traffic.class': 'test'})
        b.counter('oaef-loadgen', 'oaef.loadgen.requests.scheduled', '{request}', g, test_rate[flow] * dt)
        b.counter('oaef-loadgen', 'oaef.loadgen.requests.sent', '{request}', dict(g, outcome='sent'), test_rate[flow] * dt * sent_ratio)
        b.gauge('oaef-loadgen', 'oaef.loadgen.target_rps', '', dict(base, **{'oaef.flow': flow}), test_rate[flow])
        b.histogram('oaef-loadgen', 'oaef.loadgen.client.duration', dict(base, **{'oaef.flow': flow}),
                    test_rate[flow] * dt, lat * 1.08 + 0.01)
    b.histogram('oaef-loadgen', 'oaef.loadgen.send.lag', base, target * dt, 0.002 if level < 1.0 else 0.03)
    b.gauge('oaef-loadgen', 'oaef.loadgen.cpu.utilization', '', dict(base, **{'host.name': 'gen-1'}), 0.15 + 0.55 * level)

    # ---------------------------------------------------------------- tiers, capacity model
    for t, cap in TIERS.items():
        tl = dict(base, **{'oaef.tier': t})
        b.gauge('oaef-capacity-model', 'oaef.resource.utilization', '', dict(tl, **{'oaef.resource': 'cpu'}), util[t])
        b.gauge('oaef-capacity-model', 'oaef.resource.utilization', '', dict(tl, **{'oaef.resource': 'memory'}),
                0.45 + 0.25 * util[t])
        b.gauge('oaef-capacity-model', 'oaef.tier.demand_rps', '', tl, demand[t])
        b.gauge('oaef-capacity-model', 'oaef.capacity_model.capacity_rps', '', tl, cap * 0.85)
        b.gauge('oaef-capacity-model', 'oaef.unit_cost.cpu', 's', tl, 0.010 * (1 + 0.25 * util[t]))
    b.gauge('oaef-capacity-model', 'oaef.resource.utilization', '', dict(base, **{'oaef.tier': 'hsm', 'oaef.resource': 'operations'}), hsm_util)
    for t, days in (('ida-auth', 410.0), ('database', 160.0), ('regproc', 75.0), ('hsm', 120.0)):
        b.gauge('oaef-capacity-model', 'oaef.capacity.forecast.days_to_shortfall', '', dict(base, **{'oaef.tier': t}), days)
    for comp, ratio in (('ida-auth', 1.35), ('regproc-upload', 0.85), ('syncdata', 1.05)):
        b.gauge('oaef-capacity-model', 'oaef.capacity.calculator_ratio', '', dict(base, **{'oaef.component': comp}), ratio)
    b.gauge('oaef-capacity-model', 'oaef.data_tier.identities', '', base, state['identities'])
    b.gauge('oaef-capacity-model', 'oaef.data_tier.traffic_days', '', base, 30.0)

    # ---------------------------------------------------------------- data stores, queues, storage, HSM
    u_db = util['database']
    b.gauge('database', 'oaef.db.replication_lag', 's', dict(base, **{'application_name': 'standby-1'}),
            0.2 + 6 * max(0.0, u_db - 0.8))
    state['traffic_bytes'] += auth * dt * 600
    b.gauge('database', 'oaef.db.relation_size', 'By', dict(base, **{'oaef.store.kind': 'identity'}), state['identities'] * 20e3)
    b.gauge('database', 'oaef.db.relation_size', 'By', dict(base, **{'oaef.store.kind': 'traffic'}), state['traffic_bytes'])
    want = sum(auth * k for k in (30, 6, 2, 4)) + (6000.0 if name == 'step-70' else 0.0)   # step-70: backup reads
    served = min(want, ENVELOPES[('storage', 'iops')])            # the array stops at its envelope (hard limit)
    state['iops_total'], state['iops_u'] = want, want / ENVELOPES[('storage', 'iops')]
    heal_extra = 1.5 if state.get('heal', 0.0) > 0 else 1.0
    for vol, lat0, iops0 in (('db-data', 0.0025, 30), ('db-redo', 0.0008, 6), ('object-store', 0.004, 2), ('logs', 0.003, 4)):
        vl = dict(base, **{'oaef.volume': vol})
        extra = heal_extra if vol == 'object-store' else 1.0
        b.gauge('storage-array', 'oaef.storage.latency_p99', 's', vl,
                lat0 * (1 + 3 * u_db ** 2) * cliff(state['iops_u']) * extra * RNG.uniform(0.95, 1.05))
        share = served / max(want, 1e-9)
        b.gauge('storage-array', 'oaef.storage.volume_iops', '', dict(vl, direction='read'), auth * iops0 * 0.7 * share)
        b.gauge('storage-array', 'oaef.storage.volume_iops', '', dict(vl, direction='write'), auth * iops0 * 0.3 * share)
    for op, rate in hsm_ops.items():
        b.counter('hsm', 'oaef.hsm.operations', '{operation}', dict(base, **{'oaef.hsm.operation': op, 'outcome': 'ok'}), rate * dt)
        b.counter('hsm', 'oaef.hsm.operations', '{operation}', dict(base, **{'oaef.hsm.operation': op, 'outcome': 'error'}),
                  rate * dt * max(0.0, hsm_util - 0.95))
    b.gauge('hsm', 'oaef.hsm.utilization', '', dict(base, instance='hsm-a'), hsm_util)

    u_rp = util['regproc']
    state['backlog'] = max(0.0, state['backlog'] + (demand['regproc'] - TIERS['regproc'] * 0.9) * dt)
    state['age'] = max(2.0, state['age'] + (dt * (u_rp - 0.85) * 10 if u_rp > 0.85 else -dt))
    for q, depth in (('regproc-bus', state['backlog']), ('abis-request', state['abis_queue'])):
        b.gauge('broker', 'oaef.broker.oldest_message_age', 's', dict(base, **{'oaef.queue': q}),
                state['age'] if q == 'regproc-bus' else 1 + state['abis_queue'] / 50)
        b.gauge('broker', 'oaef.broker.queue_depth', '', dict(base, **{'oaef.queue': q}), depth)
    enrol = demand['regproc']
    for stage in ('packet-validator', 'quality-check', 'demo-dedup', 'bio-dedup', 'uin-generator'):
        sl = dict(base, **{'mosip.stage': stage})
        b.counter('regproc', 'mosip.regproc.stage.processed', '{packet}', dict(sl, **{'mosip.stage.status': 'SUCCESS'}),
                  min(enrol, TIERS['regproc'] * 0.9) * dt)
        b.counter('regproc', 'mosip.regproc.stage.processed', '{packet}', dict(sl, **{'mosip.stage.status': 'FAILED'}),
                  enrol * dt * 0.002)
        b.gauge('regproc', 'mosip.regproc.backlog', '', sl, state['backlog'] if stage == 'bio-dedup' else state['backlog'] * 0.05)
    for cls in ('real', 'test'):
        b.histogram('regproc', 'mosip.rid_to_nin.duration', dict(base, **{'oaef.traffic.class': cls}),
                    enrol * dt * (0.2 if cls == 'real' else 0.8), 900 * (1 + state['backlog'] / 2000), 0.5)
        b.counter('regproc', 'mosip.dedup.hits', '{hit}', dict(base, **{'oaef.traffic.class': cls}), enrol * dt * 0.005)
    state['adj'] = max(0.0, state['adj'] + RNG.uniform(-3, 4))
    b.gauge('regproc', 'mosip.adjudication.queue_size', '', base, state['adj'])
    b.gauge('regproc', 'mosip.adjudication.oldest_age', 's', base, 3600 + 40 * state['adj'])
    state['pool'] -= enrol * dt * 0.8
    b.gauge('regproc', 'mosip.uin.pool_unused', '', base, state['pool'])

    platform(b, base, name, level, util, hsm_util, auth, state, dt)

    # ---------------------------------------------------------------- notifications (segregation: test only to sinks)
    otp = test_rate['auth.otp'] + real_rate['auth.otp']
    for cls, dest, share in (('real', 'real', real_rate['auth.otp'] / otp), ('test', 'sink', test_rate['auth.otp'] / otp)):
        nl = dict(base, **{'mosip.notification.channel': 'sms', 'outcome': 'success', 'oaef.traffic.class': cls,
                           'oaef.destination.class': dest})
        b.counter('notifier', 'mosip.notification.sent', '{message}', nl, otp * share * dt)
    b.counter('edge-gateway', 'oaef.edge.ratelimit.rejected', '{request}',
              dict(base, **{'mosip.partner.category': 'test'}), max(0.0, target - CAPACITY_RPS) * 0.3 * dt)

    # ---------------------------------------------------------------- biometrics and migration
    state['gallery'] += state['migration_rps'] * dt
    state['identities'] += state['migration_rps'] * dt
    scale = (state['gallery'] / 1e6) ** 0.9
    insert_lat = 0.6 * scale
    state['abis_queue'] = max(0.0, state['abis_queue'] + (state['migration_rps'] - 30.0 / scale) * dt)
    b.histogram('abis', 'mosip.abis.search.duration', dict(base, **{'mosip.abis.operation': 'insert'}),
                state['migration_rps'] * dt, insert_lat, 0.3)
    b.histogram('abis', 'mosip.abis.search.duration', dict(base, **{'mosip.abis.operation': 'identify'}),
                enrol * dt, insert_lat * 0.9, 0.3)
    for mod, share in (('finger', 1.0), ('iris', 0.98), ('face', 1.0)):
        b.gauge('abis', 'mosip.abis.gallery_records', '', dict(base, **{'mosip.modality': mod}), state['gallery'] * share)
    b.gauge('abis', 'mosip.abis.queue_depth', '', base, state['abis_queue'])
    for mod, fnir, fpir in (('finger', 0.004, 0.0004), ('iris', 0.006, 0.0002), ('face', 0.02, 0.003)):
        for cp, f in (('1e5', 1.0), ('1e6', 1.6)):
            cl = dict(base, **{'mosip.modality': mod, 'oaef.checkpoint': cp})
            b.gauge('abis', 'oaef.biometric.error_rate', '', dict(cl, metric='fnir'), fnir)
            b.gauge('abis', 'oaef.biometric.error_rate', '', dict(cl, metric='fpir'), fpir * f)
    ok = state['migration_rps'] * dt * 0.998
    b.counter('migration-tool', 'mosip.migration.records', '{record}', dict(base, outcome='ok'), ok)
    b.counter('migration-tool', 'mosip.migration.records', '{record}', dict(base, outcome='failed'), state['migration_rps'] * dt * 0.002)
    state['planned'] += 26.0 * dt
    b.gauge('migration-tool', 'mosip.migration.planned_records', '', base, state['planned'])
    b.gauge('migration-tool', 'mosip.migration.target_records', '', base, 2_000_000.0)

    # ---------------------------------------------------------------- segregation, monitors, pipeline
    now_s = time.time()
    for chk in CHECKS:
        cl = dict(base, **{'oaef.check.id': chk})
        b.gauge('oaef-segregation-checker', 'oaef.segregation.check.violations', '', cl, 0.0)
        b.gauge('oaef-segregation-checker', 'oaef.segregation.check.last_run_timestamp', 's', cl, now_s - RNG.uniform(60, 3600))
    for st, n in (('active', 250.0), ('retired', 40.0)):
        b.gauge('oaef-segregation-checker', 'oaef.test.identities', '', dict(base, **{'oaef.identity.state': st}), n)
    for store_name in ('repository', 'identity-cache', 'gallery', 'object-store'):
        b.gauge('oaef-segregation-checker', 'oaef.purge.remaining_records', '', dict(base, **{'oaef.store': store_name}), 0.0)
    b.gauge('oaef-segregation-checker', 'oaef.test.window.open', '',
            dict(base, **{'oaef.test.window.id': 'TW-DEMO-01', 'oaef.test.kind': 'capacity'}), 1.0)
    for mon, d0 in MONITORS.items():
        failing = mon == 'SYN-03' and name == 'stress-110'
        ml = dict(base, **{'oaef.monitor.id': mon})
        b.gauge('oaef-synthetic-monitor', 'oaef.synthetic.probe.success', '', ml, 0.0 if failing else 1.0)
        b.gauge('oaef-synthetic-monitor', 'oaef.synthetic.probe.duration', 's', ml, d0 * queueing(util['ida-auth'] * 0.9))
    b.gauge('oaef-canary', 'oaef.canary.age', 's', base, RNG.uniform(5, 15))
    return b.payload()



# ---------------------------------------------------------------------------------------------------------------------
# Platform layers with hard limits (virtualisation, OS, Kubernetes, database waits, cache, edge appliances, object store,
# portals, backup). Each layer has a DEMO envelope: below it the signals move smoothly, at it they break (cliff).
ENVELOPES = {('hsm', 'ops_per_s'): 1200.0, ('storage', 'iops'): 9000.0, ('firewall', 'sessions'): 1.0,
             ('cache', 'memory'): 1.0, ('load_balancer', 'connections'): 60000.0, ('matcher', 'comparisons_per_s'): 4.0e8}


def cliff(u, knee=0.9, steep=25.0):
    """Multiplier that stays near 1 below the knee and rises steeply past it (hard limit, not a smooth curve)."""
    return 1.0 + (steep * (u - knee) if u > knee else 0.0)


def platform(b, base, name, level, util, hsm_util, auth, state, dt):
    vms = {'db-01': util['database'], 'db-02': util['database'] * 0.9, 'app-07': util['ida-auth'], 'objstore-02': 0.4}
    over = 1.5
    for vm, u in vms.items():
        vl = dict(base, **{'oaef.vm': vm, 'oaef.vhost': 'host-0' + vm[-1], 'oaef.vcluster': 'cluster-a'})
        ready = 0.008 + 0.002 * u + (0.08 * (level - 0.85) / 0.25 if level > 0.85 else 0.0)
        b.gauge('hypervisor', 'oaef.virt.vm.cpu.ready_ratio', '', vl, ready)
        b.gauge('hypervisor', 'oaef.virt.vm.cpu.costop_ratio', '', vl, ready * 0.25)
        balloon = 2.0e9 if name == 'stress-110' and vm.startswith('app') else 0.0
        b.gauge('hypervisor', 'oaef.virt.vm.memory.balloon', 'By', vl, balloon)
        b.gauge('hypervisor', 'oaef.virt.vm.memory.swapped', 'By', vl, balloon * 0.1)
        for direction, lat0 in (('read', 0.0012), ('write', 0.0009)):
            b.gauge('hypervisor', 'oaef.virt.vdisk.latency', 's',
                    dict(base, **{'oaef.vm': vm, 'oaef.datastore': 'ds-' + vm.split('-')[0], 'direction': direction}),
                    lat0 * cliff(state['iops_u']) * (1 + u))
    b.gauge('hypervisor', 'oaef.virt.cluster.cpu.overcommit_ratio', '', dict(base, **{'oaef.vcluster': 'cluster-a'}), over)
    b.gauge('hypervisor', 'oaef.virt.host.cpu.utilization', '', dict(base, **{'oaef.vhost': 'host-01'}), min(0.3 + 0.6 * level, 0.99))

    # operating system: pressure stall, page faults, file descriptors (counters are cumulative)
    for node in ('node-1', 'node-2'):   # one resource per node: its instance label comes from service.instance.id
        nl = dict(base)
        io_wait = 0.02 + 0.25 * max(0.0, state['iops_u'] - 0.6)
        mem_wait = 0.0 + (0.15 if name == 'stress-110' else 0.0)
        cpu_wait = 0.01 + 0.3 * max(0.0, util['ida-auth'] - 0.7)
        b.counter(node, 'node_pressure_io_waiting', 's', nl, io_wait * dt)
        b.counter(node, 'node_pressure_memory_waiting', 's', nl, mem_wait * dt)
        b.counter(node, 'node_pressure_cpu_waiting', 's', nl, cpu_wait * dt)
        state['pgmaj_' + node] = state.get('pgmaj_' + node, 0.0) + (1.0 + (300.0 if name == 'stress-110' else 0.0)) * dt
        b.gauge(node, 'node_vmstat_pgmajfault', '', nl, state['pgmaj_' + node])
        b.gauge(node, 'node_filefd_allocated', '', nl, 6000 + 40000 * level)
        b.gauge(node, 'node_filefd_maximum', '', nl, 524288)

    # Kubernetes control plane: allocatable exhausted during the last steps (pending pods)
    pending = 0.0 if level < 0.85 else (3.0 if level < 1.0 else 9.0)
    for phase, n in (('Running', 180.0), ('Pending', pending)):
        b.gauge('kube-control-plane', 'kube_pod_status_phase', '', dict(base, namespace='ida', phase=phase), n)
    b.histogram('kube-control-plane', 'apiserver_request_duration', dict(base, verb='LIST', resource='pods'),
                40 * dt, 0.05 * (1 + pending / 3))

    # database waits and commit latency
    u_db = util['database']
    for wc, w in (('User I/O', 0.4 * cliff(state['iops_u'])), ('Commit', 0.2 * cliff(state['iops_u'])),
                  ('Cluster', 0.3 * (1 + 4 * u_db ** 2)), ('Concurrency', 0.1 * (1 + 3 * u_db ** 3))):
        b.counter('database', 'oaef.db.wait', 's', dict(base, instance='db-1', wait_class=wc), w * u_db * dt)
    b.histogram('database', 'oaef.db.commit.latency', dict(base, instance='db-1'), auth * 3 * dt,
                0.0008 * cliff(state['iops_u']), 0.3)

    # cache: working set grows with load; at the maximum memory the evictions start and hits fall (cliff)
    maxmem = 8.0e9
    state['cache_used'] = min(maxmem, 3.0e9 + 5.6e9 * level)
    full = state['cache_used'] >= maxmem
    hit = 0.95 if not full else 0.72
    ops = auth * 4
    cl = dict(base, instance='cache-1')
    b.gauge('redis', 'redis_memory_used', 'By', cl, state['cache_used'])
    b.gauge('redis', 'redis_memory_max', 'By', cl, maxmem)
    b.counter('redis', 'redis_evicted_keys', '{key}', cl, (ops * 0.2 if full else 0.0) * dt)
    b.counter('redis', 'redis_keyspace_hits', '{hit}', cl, ops * hit * dt)
    b.counter('redis', 'redis_keyspace_misses', '{miss}', cl, ops * (1 - hit) * dt)
    for cmd, share, lat in (('get', 0.8, 0.00008), ('set', 0.2, 0.0001)):
        n = ops * share * dt
        b.counter('redis', 'redis_commands', '{call}', dict(cl, cmd=cmd), n)
        b.counter('redis', 'redis_commands_duration', 's', dict(cl, cmd=cmd), n * lat * (3.0 if full else 1.0))

    # edge appliances: pool member lost in step-70, firewall session table full at stress, DDoS false positive at stress
    for m in ('auth-1', 'auth-2', 'auth-3'):
        up = 0.0 if (name == 'step-70' and m == 'auth-3') else 1.0
        b.gauge('edge-appliances', 'oaef.edge.pool.member.up', '', dict(base, **{'oaef.edge.device': 'lb-1', 'pool': 'auth', 'member': m}), up)
    b.histogram('edge-appliances', 'oaef.edge.waf.inspection', dict(base, **{'oaef.edge.device': 'waf-1'}), auth * dt,
                0.002 * (1 + level), 0.4)
    b.gauge('edge-appliances', 'oaef.edge.ddos.mitigation.active', '',
            dict(base, **{'oaef.edge.device': 'ddos-1', 'protection': 'http-flood'}), 1.0 if name == 'stress-110' else 0.0)
    sessions = min(1.0, 0.15 + 0.8 * level)
    b.gauge('edge-appliances', 'oaef.edge.firewall.sessions_ratio', '', dict(base, **{'oaef.edge.device': 'fw-1'}), sessions)

    # object store: a drive is lost at step-50, healing competes with the load until it drains
    if name == 'step-50' and not state.get('healed'):
        state['heal'] = max(state.get('heal', 0.0), 60000.0)
        state['healed'] = True
    state['heal'] = max(0.0, state.get('heal', 0.0) - 150.0 * dt)
    b.gauge('object-store', 'oaef.objectstore.heal.pending_objects', '{object}', base, state['heal'])

    # portals: render time per page, caches (cold after warm-up), queue past the knee
    u_p = util['portal']
    for page, base_lat in (('home', 0.08), ('status', 0.15), ('profile', 0.22)):
        b.histogram('portal', 'oaef.ssr.render.duration', dict(base, **{'oaef.site': 'citizen-portal', 'page': page}),
                    40 * level * dt + 1, base_lat * queueing(min(u_p, 0.97)) * (2.0 if name == 'warm-up' else 1.0))
    for cache, hr in (('page', 0.6), ('fragment', 0.92)):
        b.gauge('portal', 'oaef.ssr.cache.hit_ratio', '', dict(base, **{'oaef.site': 'citizen-portal', 'cache': cache}),
                hr * (0.35 if name == 'warm-up' else 1.0))
    b.gauge('portal', 'oaef.ssr.render.queue', '{request}', dict(base, **{'oaef.site': 'citizen-portal'}), max(0.0, (u_p - 0.85) * 400))
    b.gauge('portal', 'oaef.ssr.render.threads_busy_ratio', '', dict(base, **{'oaef.site': 'citizen-portal'}), min(u_p * 1.05, 1.0))
    pages = 40 * level + 1
    fallback = min(0.6, max(0.0, (u_p - 0.85) * 4))          # demo threshold: render threads above 85 % busy
    cached = 0.6 * (0.35 if name == 'warm-up' else 1.0)
    for mode, share in (('cache', cached * (1 - fallback)), ('ssr', (1 - cached) * (1 - fallback)), ('csr_fallback', fallback)):
        b.counter('portal', 'oaef.ssr.pages.served', '{page}', dict(base, **{'oaef.site': 'citizen-portal', 'mode': mode}), pages * share * dt)

    # backup: a full database backup runs during step-70 (window overlapping the load)
    running = name == 'step-70'
    b.gauge('backup', 'oaef.backup.throughput_bytes_per_second', '', dict(base, **{'oaef.backup.job': 'db-full'}), 4.0e8 if running else 0.0)
    b.gauge('backup', 'oaef.backup.job.duration', 's', dict(base, **{'oaef.backup.job': 'db-full', 'target': 'dedup'}), 14400.0)
    b.gauge('backup', 'oaef.backup.restore.duration', 's', dict(base, **{'oaef.backup.job': 'db-full'}), 21600.0)

    # hard limits: demand / supplier-guaranteed envelope (capacity-model job)
    demand = {('hsm', 'ops_per_s'): hsm_util * 1200.0, ('storage', 'iops'): state['iops_total'],
              ('firewall', 'sessions'): sessions, ('cache', 'memory'): state['cache_used'] / maxmem,
              ('load_balancer', 'connections'): 8000 + 40000 * level,
              ('matcher', 'comparisons_per_s'): state['migration_rps'] * state['gallery'] * 0.5}
    for (layer, limit), env in ENVELOPES.items():
        b.gauge('oaef-capacity-model', 'oaef.hard_limit.utilization', '',
                dict(base, **{'oaef.layer': layer, 'oaef.limit': limit}), demand[(layer, limit)] / env)


def u_db_for(util):
    return util['database']


# ---------------------------------------------------------------------------------------------------------------------
# Sampled traces and correlated logs: a few transactions per flow and batch, with the interfaces of their path, so that a
# slow or failed request can be followed from a panel to its trace (exemplar) and to its logs. Synthetic values only.
def _hex(n):
    return ''.join(RNG.choice('0123456789abcdef') for _ in range(n))


def sample_traces(state, base_res, per_flow=2):
    now = time.time_ns()
    spans_by_svc, logs = {}, []
    for flow, (svc, lat, err, u_db, hsm_u) in state.get('flowstats', {}).items():
        for _ in range(per_flow):
            tid, total = _hex(32), max(0.005, RNG.lognormvariate(math.log(lat), 0.35))
            failed = RNG.random() < min(0.5, err * 20)      # oversampled failures, so they can be found in the demo
            start = now - int(total * 1e9)
            root, srv = _hex(16), _hex(16)
            db_share = 0.25 + 0.6 * max(0.0, u_db - 0.6)     # the database takes the time near the storage cliff
            km_share = 0.10 + 0.5 * max(0.0, hsm_u - 0.7) if flow.startswith('auth') or flow == 'ekyc' else 0.0
            parts = [('edge-gateway', root, '', f'POST /{flow}', 2, start, total),
                     (svc, srv, root, f'{flow} server', 2, start + int(total * 0.03e9), total * 0.94)]
            t = start + int(total * 0.05e9)
            if km_share:
                parts.append(('keymanager', _hex(16), srv, 'keymanager decrypt (HSM)', 3, t, total * km_share)); t += int(total * km_share * 1e9)
            parts.append(('cache', _hex(16), srv, 'cache GET identity', 3, t, total * 0.03)); t += int(total * 0.03e9)
            parts.append(('database', _hex(16), srv, 'SELECT identity / INSERT auth_transaction', 3, t, total * db_share))
            for name, sid, parent, op, kind, st, dur in parts:
                status = {'code': 2, 'message': 'upstream timeout'} if failed and name in (svc, 'edge-gateway') else {'code': 1}
                span = {'traceId': tid, 'spanId': sid, 'parentSpanId': parent, 'name': op, 'kind': kind,
                        'startTimeUnixNano': str(st), 'endTimeUnixNano': str(st + int(dur * 1e9)), 'status': status,
                        'attributes': attrs({'oaef.flow': flow, 'oaef.traffic.class': 'test', 'oaef.test.kind': 'capacity'})}
                spans_by_svc.setdefault(name, []).append(span)
            logs.append((svc, {'timeUnixNano': str(now), 'traceId': tid, 'spanId': srv,
                               'severityNumber': 17 if failed else 9, 'severityText': 'ERROR' if failed else 'INFO',
                               'body': {'stringValue': f'{flow} {"failed: upstream timeout" if failed else "completed"} in {total * 1000:.0f} ms'},
                               'attributes': attrs({'oaef.flow': flow, 'oaef.traffic.class': 'test'})}))
    traces = {'resourceSpans': [{'resource': {'attributes': attrs(dict(base_res, **{'service.name': svc, 'service.namespace': 'oaef-demo'}))},
                                 'scopeSpans': [{'scope': {'name': 'oaef-capacity-demo'}, 'spans': sp}]} for svc, sp in spans_by_svc.items()]}
    by_svc = {}
    for svc, rec in logs:
        by_svc.setdefault(svc, []).append(rec)
    logdoc = {'resourceLogs': [{'resource': {'attributes': attrs(dict(base_res, **{'service.name': svc, 'service.namespace': 'oaef-demo'}))},
                                'scopeLogs': [{'scope': {'name': 'oaef-capacity-demo'}, 'logRecords': recs}]} for svc, recs in by_svc.items()]}
    return traces, logdoc

def event(name, attributes):
    return {'resourceLogs': [{'resource': {'attributes': attrs({'service.name': 'oaef-loadgen', 'service.namespace': 'oaef-demo'})},
                              'scopeLogs': [{'scope': {'name': 'oaef-capacity-demo'}, 'logRecords': [{
                                  'timeUnixNano': str(time.time_ns()), 'severityNumber': 9, 'severityText': 'INFO',
                                  'body': {'stringValue': name}, 'eventName': name,
                                  'attributes': attrs(dict({'event.name': name, 'cicd.pipeline.run.id': RUN_ID}, **attributes))}]}]}]}


def headers():
    h = {'Content-Type': 'application/json'}
    for pair in filter(None, (p.strip() for p in os.environ.get('OTEL_EXPORTER_OTLP_HEADERS', '').split(','))):
        k, _, v = pair.partition('=')
        h[urllib.parse.unquote(k.strip())] = urllib.parse.unquote(v.strip())
    return h


def post(endpoint, path, doc):
    req = urllib.request.Request(endpoint + path, data=json.dumps(doc).encode(), headers=headers())
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status
    except Exception as exc:  # noqa: BLE001 - keep the demo running
        print('  send failed:', exc, file=sys.stderr)
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('endpoint', nargs='?', default='http://localhost:4318')
    ap.add_argument('--minutes', type=float, default=20)
    ap.add_argument('--interval', type=float, default=10)
    ap.add_argument('--dry-run')
    a = ap.parse_args()
    endpoint, store = a.endpoint.rstrip('/'), Store()
    state = {'backlog': 0.0, 'age': 2.0, 'adj': 40.0, 'pool': 500_000.0, 'gallery': 1_000_000.0, 'identities': 1_000_000.0,
             'abis_queue': 0.0, 'migration_rps': 25.0, 'planned': 1_000_000.0, 'traffic_bytes': 5e9}
    if a.dry_run:
        doc = build(store, state, PHASES[2], a.interval)
        json.dump(doc, open(a.dry_run, 'w', encoding='utf-8'), indent=1)
        n = sum(len(m[k]['dataPoints']) for rm in doc['resourceMetrics'] for sm in rm['scopeMetrics']
                for m in sm['metrics'] for k in ('sum', 'gauge', 'histogram') if k in m)
        print(f'dry run: {len(doc["resourceMetrics"])} services, {n} data points -> {a.dry_run}')
        return
    duration, t0, last_phase = a.minutes * 60, time.time(), None
    print(f'run {RUN_ID}: {a.minutes} min, one batch every {a.interval} s -> {endpoint}')
    post(endpoint, '/v1/logs', event('oaef.load.run.started', {'oaef.load.profile': 'demo-step-load', 'oaef.data.tier': 'N1e6-D30'}))
    post(endpoint, '/v1/logs', event('oaef.test.window.opened', {'oaef.test.window.id': 'TW-DEMO-01', 'oaef.test.kind': 'capacity'}))
    while (elapsed := time.time() - t0) < duration:
        i, phase = phase_at(elapsed, duration)
        if phase != last_phase:
            print(f'phase {phase[0]} ({phase[1]:.0%} of demo capacity)')
            post(endpoint, '/v1/logs', event('oaef.load.phase.started', {'oaef.load.phase': phase[0],
                                                                         'oaef.load.target_rps': CAPACITY_RPS * phase[1]}))
            for ev, attrs_ in PLATFORM_EVENTS.get(phase[0], []):
                post(endpoint, '/v1/logs', event(ev, attrs_))
            last_phase = phase
        status = post(endpoint, '/v1/metrics', build(store, state, phase, a.interval))
        tr, lg = sample_traces(state, {'deployment.environment.name': ENV, 'cloud.region': SITE})
        post(endpoint, '/v1/traces', tr)
        post(endpoint, '/v1/logs', lg)
        print(f'  t+{elapsed:5.0f}s metrics HTTP {status}')
        time.sleep(a.interval)
    post(endpoint, '/v1/logs', event('oaef.load.run.completed', {'oaef.test.verdict': 'DEMO'}))
    post(endpoint, '/v1/logs', event('oaef.test.window.closed', {'oaef.test.window.id': 'TW-DEMO-01'}))
    print('done')


if __name__ == '__main__':
    main()
