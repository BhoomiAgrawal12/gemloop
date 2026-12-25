from .annotation import AnnotationCheck
from .base import Check, CheckOptions, CheckResult, CheckSkipped
from .consistency import BalanceCheck
from .egc import EGCCheck, EGCDetector
from .growth import GrowthAnalyzer, GrowthCheck

REGISTRY: dict[str, type[Check]] = {c.name: c for c in (EGCCheck, GrowthCheck, BalanceCheck, AnnotationCheck)}

__all__ = [
    "REGISTRY",
    "Check",
    "CheckOptions",
    "CheckResult",
    "CheckSkipped",
    "EGCCheck",
    "EGCDetector",
    "GrowthCheck",
    "GrowthAnalyzer",
    "BalanceCheck",
    "AnnotationCheck",
]
