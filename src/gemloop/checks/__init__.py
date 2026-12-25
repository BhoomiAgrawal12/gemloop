from .base import Check, CheckOptions, CheckResult, CheckSkipped
from .egc import EGCCheck, EGCDetector

REGISTRY: dict[str, type[Check]] = {c.name: c for c in (EGCCheck,)}

__all__ = ["REGISTRY", "Check", "CheckOptions", "CheckResult", "CheckSkipped", "EGCCheck", "EGCDetector"]
