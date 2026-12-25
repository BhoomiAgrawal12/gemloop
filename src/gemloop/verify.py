"""Compare two reports and decide whether a change improves the model."""

from __future__ import annotations

from .feedback import QualityReport, Severity, Verification
from .model import TOL


class Verifier:
    def __init__(self, growth_drop_limit: float = 0.5):
        self.growth_drop_limit = growth_drop_limit  # verified fixes may not more than halve the objective

    def compare(self, before: QualityReport, after: QualityReport, notes: list[str] | None = None) -> Verification:
        b = {i.id: i for i in before.issues}
        a = {i.id: i for i in after.issues}
        resolved = sorted(set(b) - set(a))
        introduced = sorted(set(a) - set(b))
        ob, oa = before.objective, after.objective
        ratio = (oa / ob) if (ob and oa is not None and ob > 1e-9) else None
        notes = list(notes or [])
        severe_new = [i for i in introduced if a[i].severity <= Severity.MAJOR]
        lost_growth = ob is not None and ob > TOL and (oa is None or oa <= TOL)
        # lowering an implausibly high growth rate is the point of that fix, not a regression
        big_drop = ratio is not None and ratio < self.growth_drop_limit and "GROWTH:TOO_HIGH" not in resolved
        if severe_new:
            notes.append(f"introduces {severe_new}")
        if lost_growth:
            notes.append("model no longer grows")
        elif big_drop:
            notes.append(f"objective drops to {ratio:.0%} of before")
        if severe_new or lost_growth or big_drop:
            verdict = "regresses"
        elif resolved:
            verdict = "improves"
        else:
            verdict = "neutral"
        return Verification(
            verdict=verdict,
            resolved=resolved,
            introduced=introduced,
            still_present=sorted(set(a) & set(b)),
            objective_before=ob,
            objective_after=oa,
            growth_ratio=round(ratio, 4) if ratio is not None else None,
            notes=notes,
        )
