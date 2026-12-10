# Streaming assurance backlog (proposal)
Dependencies: review existing discovery and signal catalogues, backend contracts, evidence adapters and test fixtures first. Do not duplicate them. This is a specification backlog, not implementation status.

| ID | Deliverable | Definition of done |
|---|---|---|
| DISC-01 | Capability-aware discovery contract | Expected/observed distinction; logical/physical identities; unavailable fields explicit |
| DISC-02 | Read-only adapter | Metadata only, redaction tests, denied-scope test, timestamp and fingerprints |
| SEC-A01 | Role/operation matrix | Synthetic allowed/denied operations with positive controls |
| SEC-A02 | Drift and credential lifecycle | Drift, rotation, revocation; no insecure fallback |
| SEC-A03 | Recovery-site and audit evidence | Policy parity; allowed/denied test and missing-audit classification |
| GOV-A01 | Topic/event contract and catalogue | Owners, policy, schema, retention, recovery references; unknowns explicit |
| GOV-A02 | Reconciliation oracle | Independent expected ledger; loss/duplicates/order and semantic errors classified |
| GOV-A03 | Lineage and recovery state | Evidence-linked edges, checkpoints and replay/resnapshot checks |
| OBS-A01 | Signals and alerts | Reuse existing metric and event registry; stale/missing signals explicit |
| EXP-A01 | Isolated resilience experiments | Nominal and perturbation tests; cleanup and abort policy; no production scope |
| CAP-A01 | Capacity feedback | Measure validation/audit/encryption overhead and shared recovery load |

Use synthetic example names only. All thresholds and policies are placeholders until approved for a target deployment. Separate implementation branches after review; no changes to current deployment gates in this PR.
