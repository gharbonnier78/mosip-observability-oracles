# Observability Backend Interoperability, Functional Assurance & Resilience Qualification

**Research draft v0.1 | 29 November 2026 | Public, generic architecture | Not a qualified deployment**

## Executive summary
The objective is to monitor critical identity services, report service delivery, validate expected functional behaviour, detect operational and functional drift, and establish trustworthy evidence over time. A telemetry backend is not itself an assurance engine. OpenTelemetry supports collection portability; the assurance layer must preserve the semantics and reproducibility of decisions. Elasticsearch is not uniquely capable of high availability (HA). OpenSearch and Loki can be deployed resiliently; independent-site disaster recovery (DR), evidence completeness and contractual support must be qualified end to end.

## 1. MOSIP baseline and scope
MOSIP 1.2.0 documentation describes Elasticsearch/Kibana reporting and on-prem log collection. This is a historical reference, not proof of any current installation. Inventory the actual release, components, native dashboards, data sources, transformations, refresh lag, index mappings, audit signals, permissions and deployment topology. Distinguish application search, business reporting and telemetry storage. Do not replace application search to qualify observability. This repository's deterministic oracles and golden-run workflow provide the anchor for the experiment.

## 2. Backend comparison
| Dimension | Loki OSS | OpenSearch OSS | Elasticsearch Basic / paid |
|---|---|---|---|
| Data model | Indexed stream labels, compressed chunks, structured metadata | Indexed documents, keyword/text fields | Indexed documents, keyword/text fields |
| Query | LogQL | Query DSL, Lucene, PPL/SQL depending on plugin/version | Query DSL, Lucene, ES\|QL, EQL |
| High-cardinality IDs | Structured metadata, not stream labels | Explicit mappings and cardinality controls | Explicit mappings and cardinality controls |
| Analytics | Filtering and metric queries; external correlation for temporal rules | Rich search/aggregations; version-dependent correlation | Rich search/aggregations; EQL sequences and missing events |
| Local HA | Replicated ingesters, zone-aware deployment, resilient storage | Replica shards and allocation awareness | Replica shards and allocation awareness |
| Independent sites | Object store replication, durable ingestion/replay, explicit failover; no direct CCR equivalent | Asynchronous leader/follower CCR plugin, read-only followers | CCR under compatible paid subscription; local HA in Basic |
| Grafana | Native datasource | Dedicated datasource plugin | Built-in datasource |
| Support | Commercial contracts available | Commercial providers available | Elastic subscription/partners |
| License | AGPL | Apache 2.0 | Official distribution under Elastic License; source licensing and feature entitlement vary |
| Cost drivers | Chunks, scanning, compute, retention and storage | Indexing, shards, replicas, compute, storage and operations | Similar plus applicable subscription |
Open source is not equivalent to unsupported or non-resilient. CCR is not automatic active-active, zero loss or backup. Support, security updates, lifecycle and recovery SLAs require separate assessment. Elasticsearch and OpenSearch diverged from Elasticsearch 7.10.2: query dialects, APIs and clients, ILM vs ISM, security, dashboards, CCR and snapshot compatibility are not interchangeable. Even shared DSL queries require conformance tests. Grafana offers common presentation, not a universal query language: rewrite panels, variables, alerts, correlations and extraction logic as needed.

Candidate patterns: (A) OpenSearch + Grafana + Tempo + Prometheus/Mimir as analytic candidate; (B) Loki + same components as operational efficiency comparator; (C) Elastic + same components as advanced analytics comparator; (D) Loki and OpenSearch with selective routing for technical and business/assurance signals, at additional operational complexity. No ranking is experimentally established.

## 3. Three levels of portability
```mermaid
flowchart TD
 S["Instrumented services"] --> C["OTel Collector / OTLP"]
 C --> L["Loki"]
 C --> O["OpenSearch"]
 C --> E["Elasticsearch"]
 C --> T["Tempo"]
 C --> M["Prometheus / Mimir"]
 L --> A["Field mapping / LogQL adapter"]
 O --> A2["Field mapping / DSL or PPL adapter"]
 E --> A3["Field mapping / DSL or EQL adapter"]
 T --> A4["TraceQL adapter"]
 M --> A5["PromQL adapter"]
 A & A2 & A3 & A4 & A5 --> N["Canonical evidence model"]
 N --> V["Deterministic assurance engine"]
 V --> R["Evidence / verdict / uncertainty"]
 R --> G["Grafana / ALM / audit / service decisions"]
```
1. Collection: native OTLP to Loki, qualified Elasticsearch exporter, qualified OpenSearch exporter or Data Prepper, OTLP to Tempo and suitable Prometheus/Mimir integration. Verify exporter version, mapping, retries and loss.
2. Data/query adapters: normalize names, types, timestamps, pagination, missing fields, correlation IDs and result shapes. Low-cardinality service/environment/category labels for Loki; trace/span, event, claim, execution and transaction IDs in structured metadata. Search backends use controlled keyword mappings. Version mappings, rules and adapters; no LLM in the execution path.
3. Assurance contract: express behavioural properties independently of query syntax. Native pushdown is optional and must preserve meaning. Tempo and metrics are parallel sources, not substitutes for complete business events.

## 4. Example: functional oracle
Illustrative, not a MOSIP SLA.
```yaml
claim_id: ENROLLMENT-042
trigger: enrollment.accepted
expected_event: biometric.decision
correlation_key: business.transaction.id
max_delay: 30s
expected_occurrences: 1
verdicts: [PASS, FAIL, INCONCLUSIVE]
```
Canonical fields: service.name, trace_id, span_id, event_id, event_time, observed_time, claim_id, requirement_id, activity_id, transaction_id (approved pseudonym), environment, system release, outcome. Preserve versioned source window, query hash, result completeness and provenance. Do not log biometric payloads or personal identifiers.

Examples below are illustrative and mapping-dependent, not executed queries.

| Intent | Loki | Elasticsearch | OpenSearch |
|---|---|---|---|
| Find failures for a claim | `{service_name="registration-service"} \| assurance_claim_id="ENROLLMENT-042" \| assurance_outcome="FAIL"` | DSL term filters on mapped claim and outcome fields, or ES\|QL WHERE | DSL term filters or PPL where |
| Count failures over time | count_over_time and sum by service | date_histogram + count, or ES\|QL STATS with time bucket | date_histogram + count or PPL timechart where supported |
| Missing decision within deadline | Retrieve events and correlate in engine | EQL may accelerate missing-event sequence | PPL/DSL retrieval and engine correlation unless native equivalence qualified |

For Elastic EQL, a sequence by mapped transaction ID with maxspan=30s, accepted event and missing decision clause is a candidate. It does not by itself prove exact multiplicity or telemetry completeness. For all engines deduplicate by stable event ID, define event-time ordering/tie-breakers, close windows with an explicit late-arrival allowance, compare against independent counts and record dropped events. PASS only for complete satisfying evidence, FAIL only when sufficient evidence establishes a violation; INCONCLUSIVE for incomplete evidence or open windows. Retain tamper-evident evidence separately; backend replicas do not imply immutable evidence.

## 5. Continuous service assurance and reporting
```mermaid
flowchart LR
 A["Authoritative business records"] --> B["Reporting transformations / BI"]
 A --> C["Independent control totals"]
 D["OTel functional evidence"] --> E["Reconciliation and assurance"]
 B --> E
 C --> E
 E --> F["Service indicators / drift / evidence"]
```
Validate source-to-target mapping, transformations, refresh lag, rejections, duplicates, provenance and service denominator. Compare accepted enrolments in reporting with observed transaction evidence over the same cohort/time window; discrepancies are investigation signals, not causality. Keep reporting and telemetry separate where their privacy, retention and purpose differ. Link only with approved pseudonymous keys. Proactive services include drift, capacity degradation, change impact, grievance correlation and service assurance.

## 6. End-to-end HA and DR
```mermaid
flowchart LR
 subgraph A["Site A"]
  S1["Services"] --> C1["Collectors + durable queue"] --> B1["Signal backends / HA"]
  B1 --> Q1["Assurance / dashboard"]
 end
 subgraph B["Site B"]
  S2["Services"] --> C2["Collectors + durable queue"] --> B2["Signal backends / HA"]
  B2 --> Q2["Assurance / dashboard"]
 end
 B1 -. "Qualified replication / replay" .-> B2
 C1 -. "Controlled routing / replay" .-> C2
 X["Independent backup / restore"] --- B1
 X --- B2
```
Define each component's RTO, RPO, SLO, evidence completeness, integrity and retention. Qualify collectors, persistent queue capacity, storage, Tempo, Mimir, Grafana, IAM/TLS, rules/configuration, independent backups and failback. Test partial failure, network partition, node loss, DC loss, SAN saturation, ingestion lag, duplicates and clock skew. Loss of evidence may force INCONCLUSIVE even if the monitored service stays up. No production fault injection without approval, bounded blast radius and rollback.

## 7. Qualification protocol (proposed, not executed)
| Family | Controlled experiment / evidence |
|---|---|
| Benchmark | Identical versioned synthetic corpus, versions, system BOM, workload and time ranges; throughput, bytes/event, CPU/RAM/I/O, p50/p95/p99 lookup and aggregation, retention cost, adapter effort |
| Functional parity | Golden outcomes from independent oracle; inject missing, delayed, duplicate, corrupt and out-of-order events; compare verdicts, FP/FN and completeness |
| Performance | Ramp, load, stress, soak, capacity; errors, saturation, queue lag, telemetry overhead, recovery |
| HA/DR | Pod/node/site loss, network partition, backend outage, storage fault, failover/failback, replay and restore; service and evidence RTO/RPO measured separately |
| Reporting | Cross-source controls, delayed refresh, invalid mappings, duplicates and missing rows |
| Security/operations | RBAC, TLS, isolation, data residency, backup/restore, upgrades, runbooks, evidence integrity, support escalation |
Before running, agree thresholds, workload representativity, environment and system/configuration BOM, versions, retention and expected verdicts. Freeze corpus and configuration, publish scripts, results and independent reviewer decisions. Stage gates: baseline/inventory; reproducible ingestion; parity and resilience; internal reproduction and architecture decision. Record adopt/conditional/reject by use case, not product popularity.

## 8. Technical economics and expertise
TCO = integration + migrations + recurring support/license + infrastructure + operations/upgrades + exit costs over chosen horizon. Obtain comparable per-site and fleet quotes including non-production, DR, retention, support and sizing. Benchmark before asserting Loki cheaper or an Elastic feature indispensable. Skills needed: observability engineering, search/data engineering, workload design, chaos/DR, security, assurance adapters and transfer. Product vendors and independent specialists should be assessed against objective acceptance criteria; no commercial commitments or organization-specific budgets in this public study.

## 9. Public source register
Inherited references from the 29 Nov research brief; verify against deployed versions and licensing at procurement:
- [MOSIP reporting](https://docs.mosip.io/1.2.0/id-lifecycle-management/support-systems/reporting); [on-prem installation](https://docs.mosip.io/1.2.0/setup/deploymentnew/v3-installation/on-prem-installation-guidelines)
- [Loki overview](https://grafana.com/docs/loki/latest/get-started/overview/), [OTLP](https://grafana.com/docs/loki/latest/send-data/otel/), [structured metadata](https://grafana.com/docs/loki/latest/get-started/labels/structured-metadata/), [zone-aware ingesters](https://grafana.com/docs/loki/latest/operations/zone-ingesters/)
- [Grafana OpenSearch datasource](https://grafana.com/docs/plugins/grafana-opensearch-datasource/latest/), [Elastic datasource](https://grafana.com/docs/grafana/latest/datasources/elasticsearch/)
- [OpenSearch CCR](https://docs.opensearch.org/latest/tuning-your-cluster/replication-plugin/getting-started/)
- [Elastic CCR](https://www.elastic.co/docs/deploy-manage/tools/cross-cluster-replication), [EQL](https://www.elastic.co/docs/reference/query-languages/eql), [subscriptions](https://www.elastic.co/subscriptions), [pricing](https://www.elastic.co/pricing/self-managed)
- [Collector resiliency](https://opentelemetry.io/docs/collector/resiliency/).
No production data, private architecture, internal commercial information or unpublished organizational details are included.
