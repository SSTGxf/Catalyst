"""Genesis Phase II Division II: Catalyst recovery in a controller lifecycle.

Synthetic campaign only. The final report is written on failure as well
as success, and the closing checkpoint records the real outcome. See
README.md in this package. No game launch, GPU work, benchmark, or
clock/voltage/power/driver/VBIOS change.
"""
from .campaign import Campaign, Candidate, SimulatedCrash, run_with_recovery
from .controller import (CampaignController, ControllerResult,
                         synthetic_candidates, synthetic_evaluator)
from .ledger import Entry, Ledger, fingerprint

__all__ = ["Campaign", "Candidate", "SimulatedCrash", "run_with_recovery",
           "CampaignController", "ControllerResult", "synthetic_candidates",
           "synthetic_evaluator", "Entry", "Ledger", "fingerprint"]
__version__ = "3.1.0-genesis-phase2"
