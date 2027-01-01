"""Catalyst Momentum V3 (Genesis 2027, Division II) - offline scoped."""
from .campaign import Campaign, Candidate, SimulatedCrash, run_with_recovery
from .hardware import HardwareDB, HardwareProfile
from .helix import GateConfig, GateResult, helix_gate
from .ledger import Entry, Ledger, fingerprint

__all__ = ["Campaign", "Candidate", "SimulatedCrash", "run_with_recovery",
           "HardwareDB", "HardwareProfile", "GateConfig", "GateResult",
           "helix_gate", "Entry", "Ledger", "fingerprint"]
__version__ = "3.0.0-div2"
