"""Benchmark cases: curated base model + one injected defect + ground truth."""

from __future__ import annotations

import json
import random
from dataclasses import asdict, dataclass
from pathlib import Path

import cobra

from ..assess import Assessor
from ..checks import CheckOptions
from ..model import ModelLoader, ModelView
from .defects import INJECTORS, Defect


@dataclass
class Case:
    case_id: str
    base: str
    reference: str
    defect: Defect
    base_objective: float
    base_issues: dict[str, str]  # id -> severity, issues present before the defect
    corrupted_path: str

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> Case:
        return cls(**(d | {"defect": Defect(**d["defect"])}))


class ModelCache:
    """Loads each bundled/reference model once per process."""

    _models: dict[str, cobra.Model] = {}

    @classmethod
    def get(cls, name: str) -> cobra.Model:
        if name not in cls._models:
            cls._models[name] = ModelLoader.load(name)
        return cls._models[name]


class SuiteBuilder:
    # Reference = curated model of a related organism, never the uncorrupted base itself.
    REFERENCE_FOR = {"textbook": "iJO1366", "salmonella": "iJO1366", "iJO1366": "salmonella"}
    TEXTBOOK_KINDS = ("remove_essential", "unlimited_uptake", "maintenance_off", "strip_annotations", "drop_water")
    EXTRA_SEEDS = {"reverse_irreversible": [2, 3], "proton_leak": [2, 3], "remove_essential": [2], "drop_water": [2]}

    def __init__(self, out_dir: str | Path, bases: tuple[str, ...] = ("textbook", "salmonella", "iJO1366")):
        self.out = Path(out_dir)
        self.bases = bases
        self.fast = Assessor(CheckOptions(fast=True))

    def kinds(self, base: str) -> tuple[str, ...]:
        return self.TEXTBOOK_KINDS if base == "textbook" else tuple(INJECTORS)

    def build(self) -> list[Case]:
        (self.out / "models").mkdir(parents=True, exist_ok=True)
        cases: list[Case] = []
        for base in self.bases:
            model, ref_name = ModelCache.get(base), self.REFERENCE_FOR[base]
            base_issues = {i.id: i.severity.name for i in self.fast.assess(model, base).issues}
            base_obj = ModelView(model).objective() or 0.0
            for kind in self.kinds(base):
                injector = INJECTORS[kind](ModelCache.get(ref_name))
                for seed in [1] + self.EXTRA_SEEDS.get(kind, []):
                    res = injector.inject(model, random.Random(f"{base}:{kind}:{seed}"))
                    if res is None or any(c.base == base and c.defect.targets == res[1].targets for c in cases):
                        continue
                    corrupted, defect = res
                    case_id = f"{base}__{kind}__s{seed}"
                    path = ModelLoader.save(corrupted, self.out / "models" / f"{case_id}.xml")
                    cases.append(Case(case_id, base, ref_name, defect, base_obj, base_issues, str(path)))
                    print(f"  built {case_id}: {defect.description}")
        (self.out / "cases.json").write_text(json.dumps([c.to_dict() for c in cases], indent=1))
        return cases

    @staticmethod
    def load(out_dir: str | Path) -> list[Case]:
        return [Case.from_dict(d) for d in json.loads((Path(out_dir) / "cases.json").read_text())]
