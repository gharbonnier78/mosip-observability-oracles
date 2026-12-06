# Monitoring deep dive: perimeter, messaging, log pipeline, portal rendering, platform basics and service levels

What to watch in each layer, where it saturates, where a backlog builds, and which dashboard shows it. Catalogue ids refer to `observability/catalogue/signals.yaml`. Values are examples: each deployment sets its own thresholds.

## 1. Perimeter: WAF, load balancers, firewalls, DDoS protection

| Watch | Why | Signals |
|---|---|---|
| Requests by decision (allow, block, challenge) and rule group | False positives on large payloads (biometric requests, packets) look like errors at the client | MT-EDGE-04 |
| Inspection time added per request | Grows with body size; adds to every partner call | MT-EDGE-11 |
| Data-plane CPU of each appliance | Inspection and TLS stop at the data-plane limit, not gradually | MT-EDGE-13 |
| TLS handshakes per second (full vs resumed), active connections | Reconnect storms after a restart or a partner switch | MT-EDGE-01, 02 |
| Connection and session tables (load balancer, firewall) | At 100 % new sessions are refused (cliff) | MT-EDGE-03, 09 |
| Pool member health | A member down changes the topology of the run | MT-EDGE-10 |
| DDoS mitigation state | A mitigation during a test window is a false positive or a threshold to tune | MT-EDGE-12 |
| Rate-limit rejections per partner category | Quotas protecting one partner from another | MT-EDGE-06 |

Dashboards: DSH-05 (edge), DSH-20 (envelopes and cliffs).

## 2. Messaging: Kafka and the JMS broker

The platform uses Kafka (events, WebSub) and a JMS broker (ActiveMQ for the matcher and adjudication queues). If another broker such as RabbitMQ is added, the same questions apply with its own exporter.

| Watch | Why | Signals |
|---|---|---|
| Consumer lag in messages **and in seconds** (age of the oldest message) | Seconds is what the business deadline sees; messages alone hide a slow consumer | MT-MQ-01, 02 |
| Queue depth, enqueue and dequeue rates (JMS) | Backlog building or draining (CS-23) | MT-MQ-03 |
| JMS store and memory usage | At the limit the broker blocks the senders (producer flow control): the processing pipeline stops upstream | MT-MQ-06 |
| Dead letters, expired messages | Silent loss candidates: each one is checked by the conservation oracle | MT-MQ-04 |
| Under-replicated partitions, in-sync replica shrinks, produce / fetch latency p99 | Broker health; a degraded broker is not the planned topology | MT-MQ-07 |
| Broker disk and retention | Retention shrinking under load loses replay capacity | MT-MQ-05 |

Dashboard: DSH-08.

## 3. Log, trace and event pipeline: yes, it builds backlogs

Telemetry is itself a load. At capacity it can fall behind or drop data, and an oracle that reads logs before they arrive reports a false missing-log defect.

| Watch | Why | Signals |
|---|---|---|
| Collector accepted / refused, exporter failures | Data lost at the entrance | MT-OBS-01, 02 |
| Collector sending queue against its capacity | Full queue = dropped telemetry | MT-OBS-07 |
| Ingestion lag per signal type (emission → searchable) | The backlog of the pipeline; oracles wait for it to drain | MT-OBS-06 |
| Canary freshness | End-to-end proof the pipeline works | MT-OBS-03 |
| Log store bulk rejections and write queue | Back-pressure from the log store | MT-SRCH-01 |
| Log store disk against the flood-stage watermark | Indices turn read-only: logging stops (cliff) | MT-SRCH-02 |
| Active series, stored volume per tenant | Cardinality and storage budgets | MT-OBS-04, 05 |
| SIEM events per second against the licence | Test windows and incidents raise it | MT-OBS-08 |

Rules: a run is INCONCLUSIVE when the pipeline itself is unhealthy (NIN-090, NIN-093); oracles wait until the ingestion lag is below the settle time. Scenario CS-16 drives the pipeline at twice the peak. Dashboard: DSH-16.

## 4. Portal rendering on the server, and the fallback to the browser

| Watch | Why | Signals |
|---|---|---|
| Render time per page or template | The portal's unit cost | MT-SSR-01 |
| Page and fragment cache hit ratio | A cold cache after a restart multiplies the render load | MT-SSR-02 |
| Render queue and share of render threads busy | The knee: when threads are all busy every page slows down together | MT-SSR-03 |
| Pages served by mode: server-rendered, cache, client-side fallback, shed | Shows when and how much the portal degrades | MT-SSR-04 |
| JVM heap and GC of each portal node | Long pauses stall every render | MT-CMP-08, 09 |

**Fallback to client-side rendering.** Some portal platforms can serve a static shell and let the browser render the page from API calls when the server is saturated; others cannot, and then the only protection is caching and shedding. Questions to the portal supplier:

1. Is there a fallback, and is it automatic (circuit breaker on render queue or render time) or manual (feature flag)?
2. At which threshold does it switch, and how does it switch back?
3. What does it cost elsewhere? It moves load to the API gateway and the backend for frontends, and to the citizen's device: on low-end phones and slow networks the page gets slower, and accessibility must still hold.

The demo shows the fallback starting when render threads pass 85 % busy (a demo threshold). Dashboard: DSH-19.

## 5. Platform basics: reuse the standard dashboards

Machine, VM, pod and Kubernetes views exist ready-made and should not be rebuilt:

- the dashboards shipped with the Prometheus monitoring stack for Kubernetes (cluster, namespace, pod and workload compute resources; node exporter per node; control plane);
- each exporter's own dashboard (Kafka, JMS broker, Redis, database, log store, object store);
- the hypervisor's and the storage array's own consoles for their internal detail.

The OAEF dashboards do something else: they answer the capacity and service-level questions (prediction against measurement, envelopes and cliffs, oracles, segregation) and link to those standard views for the detail. DSH-06 (compute: CPU against limits, throttling, memory, restarts, CPU ready, pressure stall, pending pods) and DSH-16 (pipeline) give the basics the capacity reading needs.

## 6. Three layers of service levels

| Layer | Examples | Computed on | Where |
|---|---|---|---|
| **Contractual** | Share of authentications within the latency objective; share of other transactions within it; share of identities issued within the deadline; availability; recovery time and point objectives | Real traffic only (`oaef_traffic_class="real"`) | DSH-02; monthly reports |
| **Internal** (per component, to protect the contractual ones) | Consumer lag in seconds, age of the oldest message, ingestion lag, cache hit ratio, render queue, demand against each envelope, error budget burn rate | All traffic, per component | Component dashboards and alerts |
| **Test** (per scenario) | Achieved rate within ± 2 %, send lag, generator CPU, zero silent loss, budgets for visible errors and late completions on the 95 % confidence bound, recovery within its budget | The run, its raw records and oracles | DSH-03 and the run report |

Each objective lives once, in the objectives register (MT-CAP-10), with its source (contract, internal decision, test plan) and its threshold.
