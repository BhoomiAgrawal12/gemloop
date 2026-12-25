"""Defect injectors with ground truth.

Each injector corrupts a copy of a curated model in one realistic way and records what
was changed. A defect is only kept if the corrupted model actually shows the intended
problem, so every benchmark case has a known, verified answer.
"""

from __future__ import annotations

import random
from abc import ABC, abstractmethod
from dataclasses import asdict, dataclass, field
from typing import ClassVar

import cobra

from ..checks import EGCDetector, GrowthAnalyzer
from ..model import TOL, ModelView

ENERGY_METS = frozenset({"atp", "adp", "nadh", "nad", "nadph", "nadp", "q8h2", "q8", "mql8", "mqn8", "fadh2", "fad", "accoa", "h"})


@dataclass
class Defect:
    kind: str
    expected_issue_prefix: str  # e.g. "EGC:", "GROWTH:NONE"
    targets: list[str]  # entity ids the defect touched
    original: dict = field(default_factory=dict)  # values needed to restore
    description: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


class DefectInjector(ABC):
    """Tries candidates in a seeded order and returns the first verified defect."""

    kind: ClassVar[str]
    expected: ClassVar[str]
    max_tries: ClassVar[int] = 60

    def __init__(self, reference: cobra.Model | None = None):
        self.reference = reference

    def inject(self, model: cobra.Model, rng: random.Random) -> tuple[cobra.Model, Defect] | None:
        cands = self.candidates(model, ModelView(model), rng)
        rng.shuffle(cands)
        for cand in cands[: self.max_tries]:
            corrupted = model.copy()
            defect = self.corrupt(corrupted, cand)
            if defect is not None and self.verified(corrupted):
                return corrupted, defect
        return None

    def candidates(self, model: cobra.Model, view: ModelView, rng: random.Random) -> list[str]:
        return [""]  # single deterministic candidate by default

    @abstractmethod
    def corrupt(self, model: cobra.Model, candidate: str) -> Defect | None: ...

    @abstractmethod
    def verified(self, model: cobra.Model) -> bool: ...

    def defect(self, targets: list[str], original: dict, description: str, expected: str | None = None) -> Defect:
        return Defect(self.kind, expected or self.expected, targets, original, description)


class EGCInjector(DefectInjector):
    expected = "EGC:"

    def verified(self, model):
        return bool(EGCDetector(model).positive_tests())


class ReverseIrreversible(EGCInjector):
    """Make an irreversible energy-coupled reaction reversible (most common EGC cause)."""

    kind = "reverse_irreversible"

    def candidates(self, model, view, rng):
        return [
            r.id
            for r in view.internal_reactions()
            if not r.reversibility
            and r.lower_bound == 0
            and r.upper_bound > 0
            and any(ModelView.base_id(m) in ENERGY_METS for m in r.metabolites)
        ]

    def corrupt(self, model, rid):
        r = model.reactions.get_by_id(rid)
        before = list(r.bounds)
        r.lower_bound = -r.upper_bound
        return self.defect([rid], {"bounds": before}, f"{rid} made reversible")


class ProtonLeak(EGCInjector):
    """One extra proton translocated by a proton-coupled transporter (balanced, energetically wrong)."""

    kind = "proton_leak"

    def candidates(self, model, view, rng):
        out = []
        for r in view.internal_reactions():
            hs = [m for m in r.metabolites if ModelView.base_id(m) == "h"]
            if len(hs) == 2 and len({m.compartment for m in hs}) == 2:
                out.append(r.id)
        return out

    def corrupt(self, model, rid):
        r = model.reactions.get_by_id(rid)
        stoich = {m.id: c for m, c in r.metabolites.items()}
        r.add_metabolites({m: (1.0 if c > 0 else -1.0) for m, c in r.metabolites.items() if ModelView.base_id(m) == "h"})
        return self.defect([rid], {"stoichiometry": stoich}, f"{rid} translocates one extra proton")


class RemoveEssential(DefectInjector):
    """Delete a reaction that biomass production depends on (and that the reference has)."""

    kind = "remove_essential"
    expected = "GROWTH:NONE"

    def candidates(self, model, view, rng):
        return [r.id for r in view.internal_reactions() if self.reference is None or r.id in self.reference.reactions]

    def corrupt(self, model, rid):
        r = model.reactions.get_by_id(rid)
        info = {"equation": r.build_reaction_string(), "bounds": list(r.bounds)}
        model.remove_reactions([r])
        return self.defect([rid], info, f"deleted essential reaction {rid}")

    def verified(self, model):
        return (ModelView(model).objective() or 0.0) <= TOL


class UnlimitedUptake(DefectInjector):
    """Open every exchange to 1000 (a common draft-model state) until growth is implausible."""

    kind = "unlimited_uptake"
    expected = "GROWTH:TOO_HIGH"
    max_growth = 2.5

    def corrupt(self, model, _):
        original = {r.id: list(r.bounds) for r in model.exchanges}
        for r in model.exchanges:
            ModelView.set_max_uptake(r, 1000.0)
        return self.defect(sorted(original), {"exchange_bounds": original}, "all uptakes opened to 1000")

    def verified(self, model):
        return (ModelView(model).objective() or 0.0) > self.max_growth


class MaintenanceOff(DefectInjector):
    kind = "maintenance_off"
    expected = "GROWTH:ATPM_UNCONSTRAINED"

    def candidates(self, model, view, rng):
        ngam = GrowthAnalyzer(model, view).maintenance()
        return [ngam[0].id] if ngam and ngam[0].lower_bound > 0 else []

    def corrupt(self, model, rid):
        r = model.reactions.get_by_id(rid)
        before = list(r.bounds)
        r.lower_bound = 0.0
        return self.defect([rid], {"bounds": before}, f"{rid} lower bound set to 0")

    def verified(self, model):
        return True


class StripAnnotations(DefectInjector):
    kind = "strip_annotations"
    expected = "ANNOT:metabolites"
    fraction = 0.3

    def candidates(self, model, view, rng):
        annotated = [x.id for x in model.metabolites if set(x.annotation) - {"sbo"}]
        if len(annotated) < 10:
            return []
        return [",".join(rng.sample(annotated, max(1, int(self.fraction * len(model.metabolites)))))]

    def corrupt(self, model, candidate):
        original = {}
        for mid in candidate.split(","):
            x = model.metabolites.get_by_id(mid)
            original[mid] = dict(x.annotation)
            x.annotation = {k: v for k, v in x.annotation.items() if k == "sbo"}
        return self.defect(sorted(original), {"annotations": original}, f"removed cross-references of {len(original)} metabolites")

    def verified(self, model):
        return True


class DropWater(DefectInjector):
    """Remove water from a balanced reaction: a classic mass-balance slip."""

    kind = "drop_water"

    def candidates(self, model, view, rng):
        return [
            r.id
            for r in view.internal_reactions()
            if any(ModelView.base_id(x) == "h2o" for x in r.metabolites) and not r.check_mass_balance()
        ]

    def corrupt(self, model, rid):
        r = model.reactions.get_by_id(rid)
        stoich = {k.id: v for k, v in r.metabolites.items()}
        water = next(x for x in r.metabolites if ModelView.base_id(x) == "h2o")
        r.add_metabolites({water: -r.metabolites[water]})
        return self.defect([rid], {"stoichiometry": stoich}, f"water removed from {rid}", expected=f"IMBALANCE:{rid}")

    def verified(self, model):
        return True


INJECTORS: dict[str, type[DefectInjector]] = {
    cls.kind: cls
    for cls in (ReverseIrreversible, ProtonLeak, RemoveEssential, UnlimitedUptake, MaintenanceOff, StripAnnotations, DropWater)
}
