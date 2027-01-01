"""Hardware database: known targets a campaign may run on.

Seed records carry only identity/architecture facts already established for
Seth's machines; anything not measured is left None rather than invented.
A profile is a claim about identity, not a performance claim: physical
validation still has to happen on the machine itself.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional


@dataclass
class HardwareProfile:
    id: str
    kind: str                      # gpu | cpu | system
    vendor: str
    name: str
    arch: str                      # e.g. RDNA1, GF110/Fermi, Zen2
    features: list[str] = field(default_factory=list)
    memory_bytes: Optional[int] = None
    cores: Optional[int] = None
    notes: str = ""
    source: str = "seed"           # seed | measured | user

    def has(self, feature: str) -> bool:
        return feature in self.features


SEED: list[HardwareProfile] = [
    HardwareProfile(
        id="rx-5700-xt", kind="gpu", vendor="AMD", name="Radeon RX 5700 XT",
        arch="RDNA1", features=["vulkan", "fp16", "wave32"],
        notes="Primary BioCompute-RDNA target; RDNA1 must not be held back "
              "by RDNA4 work. Locked profile / hotspot rule live in campaign "
              "config, not here."),
    HardwareProfile(
        id="gtx-570", kind="gpu", vendor="NVIDIA", name="GeForce GTX 570",
        arch="GF110/Fermi", features=["cuda-legacy", "fp64"],
        notes="Ferrox / SplitFrame interpolation GPU. FP64 about 176 GFLOPS."),
    HardwareProfile(
        id="ryzen-7-3800x", kind="cpu", vendor="AMD", name="Ryzen 7 3800X",
        arch="Zen2", features=["avx2", "fma", "smt"], cores=8,
        notes="Atlas / ZERO target. Two 16MB-L3 CCXs; cross-CCX is slower."),
    HardwareProfile(
        id="vm-generic", kind="system", vendor="generic", name="Offline VM",
        arch="x86-64", features=[],
        notes="Logic/compile validation only. No physical performance claim "
              "may be sourced from this profile."),
]


class HardwareDB:
    def __init__(self, profiles: Optional[list[HardwareProfile]] = None):
        self._by_id: dict[str, HardwareProfile] = {}
        for p in (SEED if profiles is None else profiles):
            self.add(p)

    def add(self, p: HardwareProfile) -> None:
        if p.id in self._by_id:
            raise ValueError(f"duplicate hardware id: {p.id}")
        self._by_id[p.id] = p

    def get(self, hw_id: str) -> HardwareProfile:
        try:
            return self._by_id[hw_id]
        except KeyError:
            raise KeyError(f"unknown hardware id: {hw_id}") from None

    def all(self) -> list[HardwareProfile]:
        return [self._by_id[k] for k in sorted(self._by_id)]

    def find(self, *, kind: Optional[str] = None, arch: Optional[str] = None,
             feature: Optional[str] = None) -> list[HardwareProfile]:
        out = self.all()
        if kind:
            out = [p for p in out if p.kind == kind]
        if arch:
            out = [p for p in out if p.arch == arch]
        if feature:
            out = [p for p in out if p.has(feature)]
        return out

    def check_compatible(self, hw_id: str, *, required_arch: Optional[str] = None,
                         required_features: Optional[list[str]] = None,
                         min_memory_bytes: Optional[int] = None) -> list[str]:
        """Return a list of incompatibility reasons; empty means compatible."""
        p = self.get(hw_id)
        reasons = []
        if required_arch and p.arch != required_arch:
            reasons.append(f"arch {p.arch} != required {required_arch}")
        for f in required_features or []:
            if not p.has(f):
                reasons.append(f"missing feature {f}")
        if min_memory_bytes is not None:
            if p.memory_bytes is None:
                reasons.append("memory unknown, cannot prove requirement")
            elif p.memory_bytes < min_memory_bytes:
                reasons.append(f"memory {p.memory_bytes} < {min_memory_bytes}")
        return reasons

    def save(self, path: Path) -> None:
        Path(path).write_text(json.dumps(
            [asdict(p) for p in self.all()], indent=2) + "\n")

    @classmethod
    def load(cls, path: Path) -> "HardwareDB":
        data = json.loads(Path(path).read_text())
        return cls([HardwareProfile(**d) for d in data])
