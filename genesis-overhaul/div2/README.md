# Division II Autonomous Engineering, Genesis 2027

Offline, VM-scoped implementation. No GitHub writes, no push, no PC access.
Nothing here makes a physical performance claim; physical validation on
Seth's machines remains a separate, explicitly authorised step, one test
at a time.

## Classification per repo

| Repo | Classification | Implemented | Explicitly not claimed |
|---|---|---|---|
| `catalyst/` | functional-scoped-offline | Momentum V3 campaign recovery + fault injection with an 838-step regression, candidate fingerprint ledger (hash-chained, idempotent replay), Helix statistical gate (median + seeded bootstrap CI), hardware DB (seed identity profiles) | GPU execution, training gain, fan/clock control |
| `atlas/` | functional-scoped-extension | Copied reference of `~/workspace/atlas` plus execution-plan / CCX scheduler policy (`Compact`/`Spread`/`SingleCcx`, physical-first, SMT opt-in, balanced contiguous tiling, L3-fit recommendation) with policy tests | Thread affinity pinning, 3800X vs 5900X parity, any measured speedup |
| `zero/` | functional-scoped-model | Benchmark manifest (schema, canonical hash, comparability with reasons) and cache characterization model (residency, near-capacity warning, stride conflict risk, boundary sweep plan) for the Zen 2 hierarchy | Measured bandwidth/latency; model output is a hypothesis for a physical run |
| `architect/` | functional-scoped-offline | Multi-repo registry (JSON), dependency graph (topo order, cycle path, transitive deps/dependents), readiness with inherited blockers, CLI (`list`/`graph`/`order`/`readiness`, `--json`, exit 0/2/1) | Touching GitHub, the network, or repos on disk |

Architect readiness over `architect/registry.div2.json` honestly reports
`atlas` READY and the other three BLOCKED on `ci`/`license` checks that
were not invented for this scope; `architect` also inherits blockers from
its dependencies.

## Run everything (offline)

```sh
./run_all.sh
```

Runs the Catalyst, ZERO, and Architect Python unit tests (stdlib only)
and builds + `ctest`s Atlas with CMake in a temp build dir.
