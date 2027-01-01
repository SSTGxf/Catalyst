#!/usr/bin/env python3
"""Run a synthetic Catalyst campaign through the controller lifecycle.

Offline and synthetic only: no game, GPU, benchmark, or hardware setting
is touched. The final report is written on success and on failure.

Exit codes: 0 complete, 2 failed (no champion / recovery exhausted),
3 blocked (evaluator or lifecycle exception, report still written).

Examples:
  python momentum/genesis_phase2/synthetic_campaign.py --state-dir build/synth-ok
  python momentum/genesis_phase2/synthetic_campaign.py --state-dir build/synth-crash \
      --candidates 838 --faults 100:torn_tail,400:crash_after_record
  python momentum/genesis_phase2/synthetic_campaign.py --state-dir build/synth-fail \
      --raise-at 5
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from momentum.genesis_phase2 import (CampaignController,
                                     synthetic_candidates,
                                     synthetic_evaluator)

FAULT_KINDS = {"crash_before_record", "crash_after_record",
               "crash_after_checkpoint", "torn_tail", "corrupt_checkpoint"}


def parse_faults(text: str) -> dict[int, str]:
    faults = {}
    for part in filter(None, (p.strip() for p in text.split(","))):
        step, _, kind = part.partition(":")
        if kind not in FAULT_KINDS:
            raise argparse.ArgumentTypeError(
                f"unknown fault {kind!r}; known: {sorted(FAULT_KINDS)}")
        faults[int(step)] = kind
    return faults


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state-dir", required=True)
    p.add_argument("--candidates", type=int, default=64)
    p.add_argument("--faults", type=parse_faults, default={})
    p.add_argument("--fail-at", type=int, default=None)
    p.add_argument("--raise-at", type=int, default=None)
    p.add_argument("--checkpoint-every", type=int, default=50)
    args = p.parse_args(argv)

    controller = CampaignController(Path(args.state_dir),
                                    checkpoint_every=args.checkpoint_every)
    result = controller.run(
        synthetic_candidates(args.candidates, fail_at=args.fail_at,
                             raise_at=args.raise_at),
        synthetic_evaluator, faults=args.faults)
    print(json.dumps({"status": result.status,
                      "evaluated": result.evaluated,
                      "failures": result.failures,
                      "restarts": result.restarts,
                      "champion_score": result.champion_score,
                      "report": result.report_path}, indent=2))
    return {"complete": 0, "failed": 2, "blocked": 3}[result.status]


if __name__ == "__main__":
    raise SystemExit(main())
