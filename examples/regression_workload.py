"""Deterministic synthetic application metric for regression-gate smoke tests."""
import json
print(json.dumps({"throughput": 100.0, "errors": 0}))
