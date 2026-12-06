# OAEF catalogue — capacity evidence, service levels and test-data segregation

Status: **draft for review** (v0.1.0). Generic and reusable: no deployment-specific figures, customer, supplier or product
names. A deployment keeps its targets, thresholds, volumes and product mapping in a **private** overlay and publishes the
values the rules need as metrics (`MT-CAP-10`, `MT-CAP-11`).

Why: a capacity plan for a national identity platform cannot rely on one full-size load test before go-live. It relies on a
**model calibrated by measurements** on several environments, and on production steps (before users, during migration,
go-live). That only works if every environment emits the same signals, every run is comparable, service levels are computed
on **real traffic only**, and test data and test traffic stay **segregated and verifiably so**. This catalogue lists what
must exist for that, as code.

| File | Content | IDs |
|---|---|---|
| `signals.yaml` | metrics by layer (test harness, edge, compute, data, storage and network, security components, biometrics, application RED, business, capacity model, pipeline, segregation), traces per flow, trace sampling, logs, OTel events, audit records | `MT-*`, `TR-*`, `LG-*`, `EV-*`, `AUD-*` |
| `probes.yaml` | what collects each signal, on which platform, owner role, status, phasing per platform | `PRB-*` |
| `siem-events.yaml` | security events for the SIEM, detections, and how test activity is handled (tagged, never suppressed) | `SIEM-*` |
| `synthetic-monitors.yaml` | black-box journeys run continuously with test identities and test partners | `SYN-*` |
| `segregation.yaml` | data classes, segregation controls, continuous leak-detection checks | `DC-*`, `SEG-*`, `SEG-CHK-*` |
| `dashboards.yaml` | dashboard specifications (source of `observability/dashboards/*.json`) | `DSH-*` |
| `alerts/oaef-rules.yaml` | Prometheus / Mimir recording and alerting rules (SLIs on real traffic, burn rates, capacity, segregation, evidence validity) | `ALR-*` |
| `reports.yaml` | reports produced from the signals and the evidence, audience and frequency | `RPT-*` |

Related: attribute registry `observability/attribute-model.md` §2.6 (traffic class, flow, criticality, test window, data
tier), WP0 additions `docs/wp0-shared-platform-requirements.md` §11.

## Design rules

1. **Span metrics before sampling.** RED metrics (`oaef_red_calls_total`, `oaef_red_duration_seconds`) are computed by the
   collector span-metrics connector on 100 % of spans, *before* tail sampling, with the dimensions `oaef.flow`,
   `oaef.traffic.class`, `mosip.auth.type`, `mosip.auth.result`. Sampling then only decides which traces are kept.
2. **Traffic class at the trust boundary.** The API gateway sets `oaef.traffic.class` (`real`, `test`,
   `synthetic_monitor`) from the authenticated client identity (test partner, test machine, monitor client), never from
   a header sent by the client. Service levels use `real` only; capacity runs read `test`.
3. **Two data dimensions.** A data tier is `(N, D)`: identities `N` (identity-driven stores) and days of traffic `D`
   already accumulated in audit, transaction and log stores (traffic-driven stores).
4. **Parameters, not literals.** Objectives, ceilings, storage commitments, lead times and baselines are published as
   metrics from the private parameters; numbers in the rules are examples.
5. **Tagged, never silenced.** Test events reach the SIEM with their test-window id; detections still run.
6. **Everything as code** (WP0-INF-08): edit the YAML, regenerate, lint, review by pull request.

## Commands

```bash
pip install pyyaml promql-parser                 # once
python3 tools/gen_dashboards.py                  # regenerate observability/dashboards/*.json
python3 tools/check_catalogue.py                 # ids, references, PromQL syntax, generated files up to date
OAEF_DENYLIST=/path/to/private-terms.txt python3 tools/check_catalogue.py   # + publication check before pushing (WP0-SEC-09)
```

Demo (Codespaces / Docker, synthetic values): `validation/demo/README.md` section D.

## Log backend

Dashboards read metrics through a Prometheus-compatible data source (Prometheus, Mimir). Only the load-phase annotations
of DSH-03 read logs; they use a Loki query. With an Elasticsearch log backend, replace that annotation query with the
equivalent query on `event.name = oaef.load.phase.started`.

## Signal contracts and platform families (v0.2 additions)

- New families with an example query and value for each signal: virtualisation (MT-VIRT), operating-system pressure (MT-OS), Kubernetes control plane (MT-K8S), database waits and commit latency (MT-DB-12, 13), Redis (MT-CACHE-02 to 04), edge appliances (MT-EDGE-10 to 12), object-store healing (MT-OBJ-03), server-side rendering (MT-SSR), backup (MT-BKP), hard limits against supplier envelopes (MT-CAP-12); probes PRB-38 to 41; events EV-50 to 54.
- `oracles/signals/platform-signals.contract.yaml`: what each probe family must make answerable before a capacity run counts (READY / OBSERVABILITY_DEFECT / INCONCLUSIVE), and the cliff at its hard limit.
- Dashboards DSH-19 (portals) and DSH-20 (hard limits and cliffs); panels added to DSH-05, 06, 07 and 09.
- `tools/check_signal_contracts.py`: structure, offline coverage by the demo emitter (`--emitter`), live evaluation (`--prom`).

