# Catalyst Genesis Phase II: recovery in the controller lifecycle

Division II integration, published on `genesis-2027`. Phase 1 ledger
recovery (hash-chained candidate ledger, torn-tail drop, idempotent
replay, checkpoint as hint only) inside a controller lifecycle modelled
on the real Momentum V2.2 controller: start, checkpoint, leaderboard,
record, restore hooks, final report.

The defect fixed: the real controller wrote its final report only on
the success path, checkpointed `complete` even after failures, and its
exception handler wrote no report. Here the final report
(`FINAL-REPORT.md` + `final.json`) is written on success, failure,
crash-recovery exhaustion, and blocker exceptions, and the closing
checkpoint records the real outcome.

`real_controller/momentum_campaign.py` is the patched copy of the real
controller; tests exercise its `final_report` with partial history
without constructing the physical campaign.

Synthetic only: no game launch, GPU work, physical benchmark, or
clock/voltage/power/driver/VBIOS change.

```sh
python momentum/genesis_phase2/synthetic_campaign.py --state-dir build/synth-ok --candidates 838 \
    --faults 100:torn_tail,300:crash_after_record
python -m unittest tests.test_momentum_genesis_phase2
```
