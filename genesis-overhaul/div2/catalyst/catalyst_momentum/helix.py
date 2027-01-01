"""Helix statistical gate.

Decides whether a candidate really beats a baseline, from repeated samples
of both, instead of trusting a single best run. A candidate passes only if:

* it is correct and causes no protected regression beyond the limit,
* there are enough samples on both sides,
* the median improvement clears the minimum effect, and
* a deterministic bootstrap confidence interval for the median ratio lies
  entirely above that minimum effect (so noise alone cannot pass it).

Ledger history never bypasses this gate: every acceptance needs fresh
samples supplied here. Stdlib only, seeded bootstrap => reproducible offline.
"""
from __future__ import annotations

import random
import statistics
from dataclasses import dataclass, field
from typing import Sequence


@dataclass
class GateConfig:
    min_effect: float = 0.02          # 2% median improvement required
    min_samples: int = 5
    max_cv: float = 0.25              # coefficient of variation ceiling
    max_protected_regression: float = 0.02
    bootstrap_iters: int = 2000
    seed: int = 2027


@dataclass
class GateResult:
    accepted: bool
    reasons: list[str] = field(default_factory=list)
    median_baseline: float = 0.0
    median_candidate: float = 0.0
    median_improvement: float = 0.0   # fraction; + means candidate faster/better
    ci_low: float = 0.0
    ci_high: float = 0.0

    def summary(self) -> str:
        verdict = "ACCEPT" if self.accepted else "REJECT"
        return (f"{verdict} median_improvement={self.median_improvement:+.2%} "
                f"CI=[{self.ci_low:+.2%},{self.ci_high:+.2%}] "
                f"reasons={'; '.join(self.reasons) or 'none'}")


def _cv(xs: Sequence[float]) -> float:
    m = statistics.fmean(xs)
    if m == 0 or len(xs) < 2:
        return float("inf")
    return statistics.pstdev(xs) / abs(m)


def _improvement(baseline_med: float, candidate_med: float,
                 higher_is_better: bool) -> float:
    if baseline_med == 0:
        return 0.0
    if higher_is_better:
        return (candidate_med - baseline_med) / abs(baseline_med)
    return (baseline_med - candidate_med) / abs(baseline_med)


def helix_gate(baseline: Sequence[float], candidate: Sequence[float], *,
               correct: bool = True, protected_regression: float = 0.0,
               higher_is_better: bool = True,
               config: GateConfig = GateConfig()) -> GateResult:
    r = GateResult(accepted=False)
    if not correct:
        r.reasons.append("correctness failed")
    if protected_regression > config.max_protected_regression:
        r.reasons.append(
            f"protected regression {protected_regression:.2%} > "
            f"{config.max_protected_regression:.2%}")
    if len(baseline) < config.min_samples or len(candidate) < config.min_samples:
        r.reasons.append(
            f"insufficient samples baseline={len(baseline)} "
            f"candidate={len(candidate)} need>={config.min_samples}")
        return r
    if any(x <= 0 for x in list(baseline) + list(candidate)):
        r.reasons.append("non-positive sample")
        return r

    r.median_baseline = statistics.median(baseline)
    r.median_candidate = statistics.median(candidate)
    r.median_improvement = _improvement(r.median_baseline, r.median_candidate,
                                        higher_is_better)
    if _cv(baseline) > config.max_cv or _cv(candidate) > config.max_cv:
        r.reasons.append(
            f"sample dispersion too high cv_baseline={_cv(baseline):.2f} "
            f"cv_candidate={_cv(candidate):.2f} max={config.max_cv:.2f}")

    # Deterministic bootstrap of the median-improvement statistic.
    rng = random.Random(config.seed)
    stats = []
    for _ in range(config.bootstrap_iters):
        b = statistics.median(rng.choices(baseline, k=len(baseline)))
        c = statistics.median(rng.choices(candidate, k=len(candidate)))
        stats.append(_improvement(b, c, higher_is_better))
    stats.sort()
    r.ci_low = stats[int(0.025 * len(stats))]
    r.ci_high = stats[min(len(stats) - 1, int(0.975 * len(stats)))]

    if r.median_improvement < config.min_effect:
        r.reasons.append(
            f"median improvement {r.median_improvement:+.2%} < "
            f"{config.min_effect:.2%} minimum effect")
    if r.ci_low < config.min_effect:
        r.reasons.append(
            f"bootstrap CI low {r.ci_low:+.2%} does not clear "
            f"{config.min_effect:.2%} (gain not reproducible)")

    r.accepted = not r.reasons
    return r
