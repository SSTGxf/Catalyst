# Momentum V3 (Genesis 2027)

Fail-closed campaign safety interfaces in `momentum/`, VM-tested in
`tests/test_momentum_v3.py`. Nothing here launches a game, benchmark, or
physical workload; physical validation still requires explicit local
approval, a free machine, and one test at a time.

Lessons from Momentum V2.2, encoded:

- **Candidate must change actual training.** `verify_training_change`
  rejects GEMM-screen results, unchanged `training_path_id`, runs under
  100 steps, and the FP32 phoenix_graph bug class (claimed dtype/path
  not the executed dtype/path).
- **Find why it failed, then repair.** `classify_failure` +
  `RepairLoop`: bounded diagnose/repair/retry, stops on unrepairable
  (e.g. device lost), no repair, no progress, or attempt exhaustion.
- **Sustained ~200 W, not bursts.** `sustained_power_gate` requires the
  mean in band and >=85% duty at/above the band floor; a 300/100 W
  alternating profile averaging 200 W fails.
- **Screen-aware gameplay.** `screen_state_gate` requires
  press_start -> main_menu -> continue_highlighted -> loading ->
  gameplay observed in order, zero inputs before confirmed gameplay,
  and aborts on game death. A manual screenshot is not validation.
- **No competing benchmarks.** `ResourceScheduler` gives cross-process
  exclusive per-resource leases with heartbeat, stale-lease reclaim,
  and FIFO waiters.
- **Checkpoint recovery.** `CheckpointStore` writes atomically with
  SHA-256 and falls back to the previous good checkpoint on a torn or
  corrupt current file, preserving champion/seen state.
- **Statistical acceptance.** `statistical_gate`: >=5 samples, relative
  MAD noise cap, median improvement, win fraction, sign-test p-value.
  Short or noisy evidence is `unverified`, never a pass.
- **Adapters.** `momentum/adapters.py` manifest for BioCompute, Atlas,
  Skate, SplitFrame: exclusive resource, evidence required, launch
  policy. Descriptors only; they launch nothing.

Classification: implemented and VM-tested interface layer. Not physical
validation, not a training improvement, no hardware numbers claimed.
