# Streaming assurance — discovery, security and governance
Status: generic implementation specification, not executed or approved for production. No programme-specific deployment assumptions.

## Purpose
Treat logical streaming domains and physical clusters as separate identifiers; discovery determines their actual binding. A system can have multiple logical domains on one cluster, or independent clusters with common infrastructure dependencies. Do not infer platform or version equivalence.

## WP1 — Discovery and configuration assurance
Collect read-only, least-privilege metadata: cluster ID, broker versions and roles, topics/partitions, replicas/ISR, cleanup and retention, quotas, client and group metadata where authorized, listener mechanisms, effective configuration and approved policy references, connector versions and state. Discover each domain and dependency independently. Never collect message payloads, private keys, passwords, production identifiers or unrestricted configuration dumps. Redact before evidence export. Use adapter-specific capability declarations; unsupported observations are unknown, not compliant.

Three states: expected (versioned contract), observed (actual metadata, effective config, timestamp and source), behaving (independent test evidence). Cross-check rather than equate deployment manifests with effective behavior. Use existing canonical model, signal catalogue and deterministic oracle interfaces. Do not add a competing inventory or telemetry namespace without review.

## WP2 — Security resilience
| Control | Required qualification evidence |
|---|---|
| SEC-01 Authentication and access | Approved least-privilege policy; positive and negative probes for topic/group/admin operations |
| SEC-02 Configuration assurance | Expected vs effective sanitized config; detection of injected policy drift |
| SEC-03 Encryption | TLS trust/hostname checks for approved paths; separately verify storage and backup encryption evidence |
| SEC-04 Monitoring/audit | Correlate independently recorded synthetic operations to audit evidence; missing telemetry is explicit |
| SEC-05 Credential lifecycle | Expiry, rotation, revocation; no insecure fallback |
| SEC-06 CDC management plane | Least privilege for capture identity, connector control API and internal topics; approved plugin provenance |
| SEC-07 Domain and recovery isolation | Positive/negative probes across domains/sites; approved destination policies; no privilege expansion |

Test states: nominal, denied operation with working positive control, certificate rotation/revocation, loss of identity dependency, failover/failback, upgrade/rollback, missing audit. Use isolated synthetic identities/topics and approved test infrastructure only. Separate read-only discovery principal from synthetic mutation principal. Do not assume transport encryption proves at-rest encryption or that all Kafka releases provide equivalent audit functions.

## WP3 — Streaming data governance
| Control | Required qualification evidence |
|---|---|
| GOV-01 Policy | Classification, retention/deletion, destination and schema policy references |
| GOV-02 Stewardship | Owner and backup for critical streams; change/recovery responsibility |
| GOV-03 Consistency | Independent authoritative synthetic ledger, matched watermarks, stable keys, counts and discrepancy classification |
| GOV-04 Quality | Schema/semantic/freshness checks; invalid-event handling |
| GOV-05 Lineage | Declared producer → transformation → topic → consumer → business effect, with observed or owner evidence |
| GOV-06 Catalogue | Metadata-only inventory and coverage; orphan topics, stale observations, missing contracts |
| GOV-07 Recovery state | Connector config/offset/status topics, schema history and checkpoints; approved replay/resnapshot procedures |

A group membership listing is not complete lineage. Internal topics have different semantics from business events. Database schema history is not a consumer-facing schema registry. No arbitrary production payload consumption. Test duplicate business effects, loss and ordering within contract scope; reconcile at comparable checkpoints, not merely aggregate counts.

## Evidence contract
Versioned spec and oracle; environment alias; run ID; logical domain; opaque physical cluster ID; observed timestamp and source; capability availability; sanitized config fingerprint; test state; expected and observed results; evidence pointers/digests; verdict PASS / FAIL / INCONCLUSIVE; limitations. A missing mandatory observation blocks PASS. Store raw sensitive evidence only under approved restricted retention, never in the public repo. No LLM on execution or verdict path.

## Delivery sequence
1. Review existing catalogues and adapters; agree extension IDs and scope.
2. Implement read-only discovery and offline synthetic fixtures; tests for missing, stale and inconsistent inputs.
3. Add deterministic security and governance validators; test positive, negative and inconclusive cases.
4. Exercise isolated runtime with synthetic fixtures, then approved representative environments.
5. Link telemetry to existing dashboards and alerts; calibrate thresholds against observed baselines.
6. Review performance overhead and recovery margin; return measured results to the capacity model.

Acceptance: reproducible versioned artifacts, no payload or credential leakage, capability-aware checks, independent evidence and explicit limits. Design status only; no implementation, tests, deploy changes or production authorization claimed.
