# Catalyst Momentum V3 (Division II)

Offline campaign logic: `campaign.py` (recovery + fault injection,
838-step regression), `ledger.py` (candidate fingerprint ledger,
hash-chained, idempotent), `helix.py` (statistical gate: correctness,
protected regression, median effect, seeded bootstrap CI; ledger history
never bypasses fresh samples), `hardware.py` (seed hardware DB; unmeasured
fields stay `None`). Recovery trusts the ledger over the checkpoint hint,
drops a torn/tampered tail, and resumes at the first unevaluated candidate.

Tests: `python3 -m unittest discover -s tests`
