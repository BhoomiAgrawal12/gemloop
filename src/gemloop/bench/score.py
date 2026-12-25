"""Deterministic scoring of a curation outcome against a case's ground truth."""

from __future__ import annotations

import cobra

from ..assess import Assessor
from ..checks import CheckOptions
from ..feedback import Severity
from ..model import ModelView
from .suite import Case


class Scorer:
    def __init__(self, growth_tolerance: float = 0.20):
        self.growth_tolerance = growth_tolerance  # final objective within +-20 % of the uncorrupted model
        self.assessor = Assessor(CheckOptions(fast=True))

    @staticmethod
    def injected_issues(case: Case, corrupted_ids: set[str]) -> set[str]:
        """Issues the defect introduced: present in the corrupted model, absent from the base model."""
        new = corrupted_ids - set(case.base_issues)
        hits = {i for i in new if i.startswith(case.defect.expected_issue_prefix)}
        return hits or new

    def score(self, case: Case, corrupted: cobra.Model, final: cobra.Model, edits: int) -> dict:
        before = self.assessor.assess(corrupted, case.case_id).ids
        after = {i.id: i for i in self.assessor.assess(final, case.case_id, 1).issues}
        target = self.injected_issues(case, before)
        unresolved = sorted(target & set(after))
        base_severe = {k for k, v in case.base_issues.items() if Severity[v] <= Severity.MAJOR}
        regressions = sorted(k for k, i in after.items() if i.severity <= Severity.MAJOR and k not in base_severe and k not in target)
        obj = ModelView(final).objective() or 0.0
        growth_ok = self.growth_ok(case, obj)
        return {
            "case_id": case.case_id,
            "kind": case.defect.kind,
            "base": case.base,
            "detected": any(i.startswith(case.defect.expected_issue_prefix) for i in before),
            "target_issues": sorted(target),
            "resolved": not unresolved,
            "unresolved": unresolved,
            "regressions": regressions,
            "objective_final": round(obj, 4),
            "objective_base": round(case.base_objective, 4),
            "growth_ok": growth_ok,
            "edits": edits,
            "exact_restore": self.exact_restore(case, final),
            "success": not unresolved and not regressions and growth_ok,
        }

    # The original medium of a model cannot be recovered from the model alone, so for medium
    # defects success means plausible growth rather than the base model's exact rate.
    MEDIUM_DEFECTS = frozenset({"unlimited_uptake"})

    def growth_ok(self, case: Case, objective: float) -> bool:
        if case.defect.kind in self.MEDIUM_DEFECTS:
            return 1e-6 < objective <= self.assessor.options.max_growth
        return abs(objective - case.base_objective) <= self.growth_tolerance * max(case.base_objective, 1e-9)

    @staticmethod
    def exact_restore(case: Case, final: cobra.Model) -> bool | None:
        """Was the injected change itself undone (rather than compensated elsewhere)?"""
        d = case.defect
        rid = d.targets[0] if d.targets else None
        if d.kind in ("reverse_irreversible", "maintenance_off"):
            return rid in final.reactions and list(final.reactions.get_by_id(rid).bounds) == d.original["bounds"]
        if d.kind in ("proton_leak", "drop_water"):
            if rid not in final.reactions:
                return False
            now = {m.id: c for m, c in final.reactions.get_by_id(rid).metabolites.items()}
            want = d.original["stoichiometry"]
            return set(now) == set(want) and all(abs(now[k] - v) < 1e-9 for k, v in want.items())
        if d.kind == "remove_essential":
            return rid in final.reactions
        return None
