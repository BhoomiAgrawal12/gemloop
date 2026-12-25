from .base import Check, CheckOptions, CheckResult, CheckSkipped
from .egc import EGCCheck, EGCDetector
from .growth import GrowthAnalyzer, GrowthCheck

REGISTRY: dict[str, type[Check]] = {c.name: c for c in (EGCCheck, GrowthCheck)}

__all__ = ["REGISTRY", "Check", "CheckOptions", "CheckResult", "CheckSkipped", "EGCCheck", "EGCDetector", "GrowthCheck", "GrowthAnalyzer"]
