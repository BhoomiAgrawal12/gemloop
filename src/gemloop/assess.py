"""Run the registered checks in priority order and assemble one structured report."""

from __future__ import annotations

from dataclasses import replace

import cobra

from .checks import REGISTRY, CheckOptions
from .feedback import Issue, QualityReport, Severity
from .model import ModelView

LIMITATIONS = [
    "EGC tests cover the 15 energy couples of Fritzemeier et al. (2017); cycles charging other metabolites are not tested.",
    "Growth plausibility uses generic limits; organism- and condition-specific expectations must come from the curator.",
    "Annotation checks measure presence and identifier format, not whether a cross-reference is biologically correct.",
    "Candidate fixes are ranked by edit cost and verified effect, not by biochemical evidence; confirm with literature or databases.",
]


class Assessor:
    """Runs a selection of checks with shared options."""

    ORDER = ("egc", "growth", "consistency", "annotation")

    def __init__(self, options: CheckOptions | None = None, checks: tuple[str, ...] = ORDER):
        self.options = options or CheckOptions()
        self.checks = tuple(c for c in self.ORDER if c in checks)

    def assess(self, model: cobra.Model, model_id: str = "model", revision: int = 0) -> QualityReport:
        view = ModelView(model)
        issues, runs, extras = [], [], {}
        for name in self.checks:
            result = REGISTRY[name](self.options).run(model, view)
            issues += result.issues
            runs += result.runs
            extras[name] = result.extra
        self.link(issues)
        return QualityReport(
            model_id=model_id,
            revision=revision,
            objective=extras.get("growth", {}).get("objective", view.objective()),
            issues=sorted(issues, key=lambda x: (x.severity, x.id)),
            checks=runs,
            limitations=LIMITATIONS,
            extras=extras,
        )

    def for_verification(self, verify_with: list[str] | None = None) -> Assessor:
        """Fast assessor for before/after comparison; always includes EGC and growth."""
        wanted = set(verify_with or self.ORDER) | {"egc", "growth"}
        return Assessor(replace(self.options, fast=True, cross_check=(), media=()), tuple(wanted))

    @staticmethod
    def link(issues: list[Issue]) -> None:
        """Cross-reference findings so an agent sees likely root causes first."""
        cycles = {i.id: {e.id for e in i.entities} for i in issues if i.id.startswith("EGC:")}
        for i in issues:
            if i.id.startswith("IMBALANCE:") and i.id not in ("IMBALANCE:MANY", "IMBALANCE:CHARGE"):
                rid = i.id.split(":", 1)[1]
                in_cycles = sorted(k for k, v in cycles.items() if rid in v)
                if in_cycles:
                    i.evidence["participates_in"] = in_cycles
                    i.severity = Severity.MAJOR
                    i.summary += f" It is part of {', '.join(in_cycles)} and is a likely root cause."
            if i.id == "GROWTH:FREE_LUNCH" and cycles:
                i.evidence["possibly_caused_by"] = sorted(cycles)
