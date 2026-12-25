"""Structured quality feedback that an LLM agent can act on and re-check.

Every finding is an :class:`Issue` with machine-readable evidence, the model entities
involved, and candidate corrections (:class:`ProposedAction`) that are verified
deterministically before anything is applied to the model.
"""

from __future__ import annotations

from enum import IntEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from .patches import Patch


class Severity(IntEnum):
    """Priority tiers, following the ordering the #280 mentors gave on 2026-12-20:
    energy-generating cycles first, then growth behaviour, then annotation."""

    CRITICAL = 1  # physically implausible (EGCs, growth from nothing)
    MAJOR = 2  # implausible predictions (no growth, unrealistic growth, no maintenance)
    MODERATE = 3  # hard to interpret or reuse (annotation, imbalance outside cycles)
    INFO = 4


class Category:
    EGC = "energy_generating_cycle"
    FREE_LUNCH = "growth_without_uptake"
    NO_GROWTH = "no_growth"
    HIGH_GROWTH = "implausible_growth_rate"
    MAINTENANCE = "atp_maintenance"
    IMBALANCE = "mass_charge_imbalance"
    ANNOTATION = "annotation_coverage"
    ANNOTATION_FORMAT = "annotation_format"


class Verification(BaseModel):
    """Result of applying patches to a copy of the model and re-running checks."""

    verdict: Literal["improves", "neutral", "regresses", "invalid"]
    resolved: list[str] = []
    introduced: list[str] = []
    still_present: list[str] = []
    objective_before: float | None = None
    objective_after: float | None = None
    growth_ratio: float | None = Field(None, description="objective_after / objective_before")
    notes: list[str] = []


class ProposedAction(BaseModel):
    patches: list[Patch]
    rationale: str
    cost: float = Field(description="Edit cost: lower is a smaller intervention (restrict < reverse < remove).")
    verification: Verification | None = None


class EntityRef(BaseModel):
    kind: Literal["reaction", "metabolite", "gene", "exchange", "model"]
    id: str
    detail: str | None = None


class Issue(BaseModel):
    id: str = Field(description="Stable identifier, e.g. 'EGC:ATP'. Same problem -> same id across revisions.")
    category: str
    severity: Severity
    title: str
    summary: str = Field(description="One or two sentences an agent can act on.")
    entities: list[EntityRef] = []
    evidence: dict[str, Any] = {}
    suggested_actions: list[ProposedAction] = []
    verify_with: list[str] = Field(default=[], description="Checks to re-run to confirm a fix.")
    confidence: Literal["high", "medium", "low"] = "high"
    references: list[str] = []

    def compact(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "severity": self.severity.name,
            "title": self.title,
            "summary": self.summary,
            "n_entities": len(self.entities),
        }


class CheckRun(BaseModel):
    name: str
    engine: str
    seconds: float
    status: Literal["ok", "skipped", "error"] = "ok"
    message: str | None = None


class QualityReport(BaseModel):
    model_id: str
    revision: int
    objective: float | None
    issues: list[Issue]
    checks: list[CheckRun]
    limitations: list[str] = []
    extras: dict[str, Any] = Field(default={}, exclude=True)

    @property
    def ids(self) -> set[str]:
        return {i.id for i in self.issues}

    @property
    def by_severity(self) -> dict[str, int]:
        out = {s.name: 0 for s in Severity}
        for i in self.issues:
            out[i.severity.name] += 1
        return out

    def issue(self, issue_id: str) -> Issue | None:
        return next((i for i in self.issues if i.id == issue_id), None)

    def compact(self, max_issues: int = 15) -> dict[str, Any]:
        ordered = sorted(self.issues, key=lambda i: (i.severity, i.id))
        return {
            "model_id": self.model_id,
            "revision": self.revision,
            "objective": self.objective,
            "counts": self.by_severity,
            "issues": [i.compact() for i in ordered[:max_issues]],
            "truncated": max(0, len(ordered) - max_issues),
            "checks": [f"{c.name} [{c.engine}] {c.status} {c.seconds:.1f}s" for c in self.checks],
            "next_step": "Call get_issue(issue_id) for evidence, then propose_fixes(issue_id).",
        }
