"""Common machinery for quality checks."""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import ClassVar

import cobra

from ..feedback import CheckRun, Issue
from ..model import ModelView


@dataclass(frozen=True)
class CheckOptions:
    cross_check: tuple[str, ...] = ()  # independent engines for EGC agreement: "memote", "refinegems"
    structural_egc: bool = True  # also report cycles masked by reactions fixed to (0, 0)
    media: tuple[str, ...] = ()  # refineGEMs media for the growth profile
    max_growth: float = 2.5  # 1/h
    growth_objective: bool = True  # False for models that do not optimise growth
    fast: bool = False  # verification mode: skip expensive evidence (minimal cycles, media, precursors)


@dataclass
class CheckResult:
    issues: list[Issue] = field(default_factory=list)
    runs: list[CheckRun] = field(default_factory=list)
    extra: dict = field(default_factory=dict)


class CheckSkipped(Exception):
    """Raised by `evaluate` when the check does not apply to this model."""


class Check(ABC):
    name: ClassVar[str]
    engine: ClassVar[str] = "gemloop"

    def __init__(self, options: CheckOptions):
        self.options = options

    def run(self, model: cobra.Model, view: ModelView) -> CheckResult:
        t0 = time.time()
        try:
            result = self.evaluate(model, view)
        except CheckSkipped as why:
            return CheckResult(runs=[CheckRun(name=self.name, engine=self.engine, seconds=0.0, status="skipped", message=str(why))])
        result.runs.insert(0, CheckRun(name=self.name, engine=self.engine, seconds=time.time() - t0))
        return result

    @abstractmethod
    def evaluate(self, model: cobra.Model, view: ModelView) -> CheckResult:
        """Return issues and extra data; additional sub-runs may be appended to `runs`."""
