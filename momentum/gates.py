"""Statistical acceptance, sustained-power, and screen-state gates.

All fail closed: missing/short/noisy evidence is "unverified", never a
pass. Power must be sustained near target (~200 W class), not bursts
that average out. Gameplay evidence must show the full screen-state
sequence before any timed input counts.
"""
import math
import statistics


def statistical_gate(baseline, candidate, min_improvement_percent=1.0,
                     min_samples=5, max_relative_mad=0.05, min_win_fraction=0.8):
    """Higher-is-better paired-ish comparison of repeated measurements."""
    for name, rows in (("baseline", baseline), ("candidate", candidate)):
        if not isinstance(rows, (list, tuple)) or len(rows) < min_samples:
            return {"status": "unverified", "reason": f"{name} needs >= {min_samples} samples"}
        if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in rows):
            return {"status": "unverified", "reason": f"{name} has invalid samples"}
    med_b, med_c = statistics.median(baseline), statistics.median(candidate)
    mad = [statistics.median(abs(v - m) for v in rows)
           for rows, m in ((baseline, med_b), (candidate, med_c))]
    if mad[0] > med_b * max_relative_mad or mad[1] > med_c * max_relative_mad:
        return {"status": "unverified", "reason": "noise (relative MAD) too high",
                "baseline_median": med_b, "candidate_median": med_c, "mad": mad}
    n = min(len(baseline), len(candidate))
    wins = sum(1 for i in range(n) if candidate[i] > baseline[i])
    win_fraction = wins / n
    improvement = (med_c - med_b) / med_b * 100.0
    # Exact one-sided sign-test p-value for wins out of n (ties count as losses).
    p_value = sum(math.comb(n, k) for k in range(wins, n + 1)) / 2 ** n
    passed = (improvement >= min_improvement_percent
              and win_fraction >= min_win_fraction and p_value <= 0.1)
    return {"status": "passed" if passed else "failed",
            "baseline_median": med_b, "candidate_median": med_c,
            "improvement_percent": improvement, "win_fraction": win_fraction,
            "sign_test_p": p_value, "mad": mad, "samples": n}


def sustained_power_gate(samples_w, target_w=200.0, band_fraction=0.15,
                         min_duty_fraction=0.85, min_samples=30):
    """Reject burst-to-target-then-drop profiles.

    Pass requires the mean in band AND at least `min_duty_fraction` of
    samples at/above target*(1-band). A profile averaging 200 W by
    alternating 300 W / 100 W fails on duty cycle.
    """
    if not isinstance(samples_w, (list, tuple)) or len(samples_w) < min_samples:
        return {"status": "unverified", "reason": f"needs >= {min_samples} power samples"}
    if any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in samples_w):
        return {"status": "unverified", "reason": "invalid power samples"}
    floor = target_w * (1 - band_fraction)
    duty = sum(1 for v in samples_w if v >= floor) / len(samples_w)
    mean = statistics.fmean(samples_w)
    in_band = target_w * (1 - band_fraction) <= mean <= target_w * (1 + band_fraction)
    passed = in_band and duty >= min_duty_fraction
    return {"status": "passed" if passed else "failed", "mean_w": mean,
            "median_w": statistics.median(samples_w), "duty_fraction": duty,
            "floor_w": floor, "target_w": target_w,
            "reason": None if passed else
            ("mean outside sustained band" if not in_band else "burst profile: duty cycle too low")}


SKATE_SEQUENCE = ["press_start", "main_menu", "continue_highlighted", "loading", "gameplay"]


def screen_state_gate(observed, sequence=SKATE_SEQUENCE, inputs_before_gameplay=0,
                      game_alive=True):
    """Screen-aware gameplay gate. Blind timed inputs never pass:
    every state must be observed in order, no skating/timed inputs may
    be sent before confirmed gameplay, and game death aborts."""
    if not game_alive:
        return {"status": "failed", "reason": "game died; inputs must stop immediately"}
    if inputs_before_gameplay:
        return {"status": "failed",
                "reason": f"{inputs_before_gameplay} inputs sent before confirmed gameplay"}
    if not isinstance(observed, (list, tuple)) or not observed:
        return {"status": "unverified", "reason": "no screen states observed"}
    pos = 0
    for state in observed:
        if pos < len(sequence) and state == sequence[pos]:
            pos += 1
    if pos < len(sequence):
        return {"status": "unverified",
                "reason": f"sequence incomplete at {sequence[pos]!r}; timing must not start",
                "confirmed_through": sequence[pos - 1] if pos else None}
    return {"status": "passed", "confirmed_through": sequence[-1]}
