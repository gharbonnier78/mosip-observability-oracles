# Load generation for capacity evidence: the public MOSIP performance scripts and what to change

MOSIP publishes JMeter test plans next to its modules. They encode request formats, request cryptography and partner set-up that take weeks to rewrite, so they are the natural starting point for capacity runs. As published, they measure throughput on a bench. They do not produce capacity evidence that can be trusted at scale. This note says why and what to change. It reflects the public repositories as of December 2026.

## What exists

| Repository (`performance-test/`) | Flows | How the load is driven | Helpers |
|---|---|---|---|
| `id-authentication` | Send OTP and OTP authentication, biometric and demographic authentication, e-KYC | Fixed threads per flow with a Constant Throughput Timer | `authentication-demo-service` builds encrypted, signed requests in advance; they expire after 24 h |
| `esignet` | OIDC login (OTP, password): CSRF, OAuth details, authentication, authorisation code, token, user info | Fixed threads, throughput timer; one plan against a mock IDA | Client assertion signed for every token call inside JMeter |
| `esignet-signup` | Registration, password reset | Fixed threads, throughput timer | Status of the asynchronous step read from the database |
| `registration` | Packet sync and upload, station data sync, RID search; bulk upload then backlog drain | Fixed threads, throughput timer; processing bridge stopped to build a backlog | Packet creator service; pre-generated machine keys |
| `performance-test-scripts` (1.2.0.x, 2022–2023) | Shared services, registration processor, IDA, pre-registration, resident services, Mimoto | Fixed threads, no throughput control | Helper plans per module |

## What to change

| Trait | Why it matters | Change |
|---|---|---|
| Closed model (fixed threads + throughput timer) | When the system slows, fewer requests are sent: latency near the knee is under-reported (coordinated omission) | Open model: JMeter Open Model Thread Group (5.5 or later, 5.6.x recommended) or k6 arrival-rate executors. Shapes from `load/shapes.yaml`, schedules from `load/loadshape_schedule.py` |
| One ramp-up, one plateau | Step, acceptance, spike, overload and failure shapes cannot be expressed | One schedule per shape (`load/shapes.yaml`) |
| Requests built in advance, valid 24 h, small files | Hot caches, no access skew, no soak longer than 24 h | Large identity pools with the production access skew; requests built at run time or rebuilt before expiry |
| Request cryptography in a helper service | The helper is part of the load path and can saturate first | Measure it; run several instances or sign inside the generator |
| Mocks (biometric SDK, OTP value, IDA, matcher) | Unit costs leave out the SDK, the OTP chain and de-duplication | Real components for unit costs; mocks only for pure server-capacity runs, flagged in the run manifest |
| Some calls go to the internal domain | The edge (WAF, load balancer, gateway) carries less load than in production | Partner and citizen flows through their production entry path |
| JMeter result files only | No live metrics, no trace context, no link to server evidence | `traceparent` and `baggage` on every request (`load/jmeter/trace-context.groovy`); generator metrics MT-GEN-01 to 06; raw records archived per run |
| Secrets in user-defined variables | Secrets end up in files and repositories | Environment or vault at run time |
| Response assertions only | A request can pass while its effect is lost | Conservation and sentinel journeys (journey oracles) next to the assertions |
| Published key material (machine keys) | Anyone can read those private keys | Generate keys per environment; never load published keys outside a bench |
| Thread counts from Little's law spreadsheets | Right only at the response time measured beforehand | In the open model the rate is set; Little's law sizes the generators: requests in flight = rate × latency |

## Checks that make a run valid

- Achieved rate within ± 2 % of the target on each plateau, send lag p99 small, generator CPU at most 70 % (MT-GEN).
- Every platform family required by the run passes its signal contract (`oracles/signals/platform-signals.contract.yaml`): `python3 tools/check_signal_contracts.py --prom URL`.
- Phase events (EV-20 to EV-22) emitted from the same schedule (`load/loadshape_schedule.py --format events`), so the dashboards annotate the phases.
