"""Momentum V3: campaign safety interfaces (Genesis 2027).

VM-testable, fail-closed building blocks learned from Momentum V2.2:
a candidate must change actual training (not just a GEMM screen), the
FP32 phoenix_graph path must be proven taken, load must be sustained
(~200 W, not bursts), Skate-style gameplay must be screen-aware, and
competing benchmarks must never share a hardware resource.

Nothing here launches a game, benchmark, or physical workload. Adapters
describe how a caller may run one under explicit local approval.
"""
from .scheduler import ResourceScheduler, Lease, ResourceBusy
from .diagnosis import classify_failure, RepairLoop, verify_training_change
from .gates import statistical_gate, sustained_power_gate, screen_state_gate
from .checkpoint import CheckpointStore
from .adapters import ADAPTERS, get_adapter, validate_manifest
from .campaign import CampaignSession, Watchdog, classify_abort, verify_rollback

__all__ = ["ResourceScheduler", "Lease", "ResourceBusy", "classify_failure",
           "RepairLoop", "verify_training_change", "statistical_gate",
           "sustained_power_gate", "screen_state_gate", "CheckpointStore",
           "ADAPTERS", "get_adapter", "validate_manifest",
           "CampaignSession", "Watchdog", "classify_abort", "verify_rollback"]
