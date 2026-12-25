"""Growth plausibility: growth from nothing, no growth, unrealistic growth, ATP maintenance.

Thresholds are configurable: not every model is meant to optimise growth (tissue models,
for example), which the #280 mentors pointed out explicitly.
"""

from __future__ import annotations

import logging
import warnings

import cobra
from cobra.flux_analysis import pfba

from ..feedback import Category, EntityRef, Issue, Severity
from ..model import TOL, ModelView
from .base import Check, CheckResult, CheckSkipped

log = logging.getLogger(__name__)

HIGH_UPTAKE = 50.0  # mmol/gDW/h


class GrowthAnalyzer:
    """Growth-related measurements on one model; every method leaves the model unchanged."""

    def __init__(self, model: cobra.Model, view: ModelView | None = None):
        self.model = model
        self.view = view or ModelView(model)

    def free_lunch(self) -> tuple[float, dict[str, float]]:
        """Objective with every uptake and sink closed. Anything above zero is created from nothing."""
        with self.model:
            for r in self.view.uptake_reactions():
                ModelView.set_max_uptake(r, 0.0)
            value = self.view.objective() or 0.0
            support: dict[str, float] = {}
            if value > TOL:
                try:
                    support = {k: round(float(v), 4) for k, v in pfba(self.model).fluxes.items() if abs(v) > TOL}
                except Exception:
                    pass
        return value, support

    def top_uptakes(self, n: int = 8) -> list[dict]:
        sol = self.model.optimize()
        if sol.status != "optimal":
            return []
        rows = []
        for r in self.view.uptake_reactions():
            up = ModelView.uptake_flux(r, sol.fluxes[r.id])
            if up > TOL:
                rows.append({"exchange": r.id, "metabolite": ", ".join(m.id for m in r.metabolites), "uptake": round(up, 3)})
        return sorted(rows, key=lambda x: -x["uptake"])[:n]

    def maintenance(self) -> list[cobra.Reaction]:
        if "ATPM" in self.model.reactions:
            return [self.model.reactions.get_by_id("ATPM")]
        try:
            from memote.support.basic import find_ngam

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return list(find_ngam(self.model))
        except Exception:
            return []

    def blocked_precursors(self, limit: int = 40) -> list[str]:
        if not self.view.biomass:
            return []
        try:
            from memote.support.biomass import find_blocked_biomass_precursors

            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                return [m.id for m in find_blocked_biomass_precursors(self.view.biomass[0], self.model)][:limit]
        except Exception as exc:
            log.debug("blocked precursor search failed: %s", exc)
            return []

    def profile(self, media: tuple[str, ...]) -> dict[str, float | str]:
        """Growth on named media from the refineGEMs media database (BiGG namespace)."""
        if not media:
            return {}
        from .media import MediaLibrary

        exchanges = self.view.boundary["exchange"]
        default = set(self.model.medium)
        out: dict[str, float | str] = {}
        for name in media:
            try:
                usable = MediaLibrary.uptakes(name, exchanges)
            except Exception as exc:
                out[name] = f"error: {str(exc)[:80]}"
                continue
            for label, medium in ((name, usable), (f"{name} (anaerobic)", {k: v for k, v in usable.items() if k != "EX_o2_e"})):
                with self.model:
                    for rid in exchanges:
                        ModelView.set_max_uptake(self.model.reactions.get_by_id(rid), medium.get(rid, 0.0))
                    out[label] = abs(round(self.view.objective() or 0.0, 4))
            if out[name] <= TOL:
                out[f"{name}: default-medium nutrients absent"] = ", ".join(sorted(default - set(usable))[:15]) or "none"
        return out


class GrowthCheck(Check):
    name = "growth"
    engine = "gemloop+memote+refinegems-media"

    def evaluate(self, model, view):
        objective = view.objective()
        if objective is None:
            raise CheckSkipped("model has no objective")
        if not self.options.growth_objective:
            raise CheckSkipped("model is not growth-optimising (growth_objective=False)")
        g = GrowthAnalyzer(model, view)
        issues = [i for i in (self._free_lunch(g, view), self._rate(g, objective), self._maintenance(g, objective)) if i]
        extra = {"objective": objective, "objective_reactions": [r.id for r in view.biomass[:3]]}
        if not self.options.fast and self.options.media:
            extra["growth_profile"] = g.profile(self.options.media)
            for i in issues:
                i.evidence["growth_on_refinegems_media"] = extra["growth_profile"]
        return CheckResult(issues=issues, extra=extra)

    def _free_lunch(self, g: GrowthAnalyzer, view: ModelView) -> Issue | None:
        lunch, support = g.free_lunch()
        if lunch <= TOL:
            return None
        active = sorted(k for k in support if k in view.all_boundary)
        return Issue(
            id="GROWTH:FREE_LUNCH",
            category=Category.FREE_LUNCH,
            severity=Severity.CRITICAL,
            title="The model grows with every uptake closed",
            summary=(
                f"Objective reaches {lunch:.4g} with all exchanges and sinks closed, so biomass is created from "
                "nothing. Typical causes: an energy-generating cycle, a mass-imbalanced reaction, or a demand "
                "reaction that can run backwards."
            ),
            entities=[EntityRef(kind="reaction", id=k) for k in active][:30],
            evidence={
                "objective_without_uptake": round(lunch, 6),
                "boundary_reactions_still_carrying_flux": active,
                "n_reactions_carrying_flux": len(support),
            },
            verify_with=["growth", "egc"],
        )

    def _rate(self, g: GrowthAnalyzer, objective: float) -> Issue | None:
        if objective <= TOL:
            blocked = [] if self.options.fast else g.blocked_precursors()
            return Issue(
                id="GROWTH:NONE",
                category=Category.NO_GROWTH,
                severity=Severity.MAJOR,
                title="No growth on the model's current medium",
                summary=(
                    "The objective cannot carry flux. "
                    + (f"{len(blocked)} biomass precursors cannot be produced, e.g. {', '.join(blocked[:5])}. " if blocked else "")
                    + "Gap-filling against a reference network or opening a missing nutrient usually fixes this."
                ),
                entities=[EntityRef(kind="metabolite", id=m) for m in blocked],
                evidence={"blocked_biomass_precursors": blocked, "objective": objective},
                verify_with=["growth"],
            )
        if objective <= self.options.max_growth:
            return None
        ups = g.top_uptakes()
        return Issue(
            id="GROWTH:TOO_HIGH",
            category=Category.HIGH_GROWTH,
            severity=Severity.MAJOR,
            title=f"Predicted growth rate {objective:.3g} 1/h is implausibly high",
            summary=(
                f"Growth {objective:.3g} 1/h exceeds the plausibility limit {self.options.max_growth} 1/h "
                f"(doubling time {0.693 / objective * 60:.0f} min). Check uptake bounds, the medium and ATP maintenance."
            ),
            entities=[EntityRef(kind="exchange", id=u["exchange"], detail=f"uptake {u['uptake']}") for u in ups],
            evidence={
                "objective": objective,
                "max_plausible_growth": self.options.max_growth,
                "top_uptakes": ups,
                "unusually_high_uptakes": [u for u in ups if u["uptake"] > HIGH_UPTAKE],
            },
            verify_with=["growth"],
            confidence="medium",
        )

    @staticmethod
    def _maintenance(g: GrowthAnalyzer, objective: float) -> Issue | None:
        ngam = g.maintenance()
        if not ngam:
            return Issue(
                id="GROWTH:NO_ATPM",
                category=Category.MAINTENANCE,
                severity=Severity.MAJOR,
                title="No non-growth-associated ATP maintenance (ATPM) reaction",
                summary="Without an ATP maintenance demand, predicted yields and growth rates are inflated.",
                verify_with=["growth"],
                confidence="medium",
            )
        atpm = ngam[0]
        if atpm.lower_bound > 0 or objective <= TOL:
            return None
        return Issue(
            id="GROWTH:ATPM_UNCONSTRAINED",
            category=Category.MAINTENANCE,
            severity=Severity.MAJOR,
            title=f"ATP maintenance reaction {atpm.id} is not enforced",
            summary=(
                f"{atpm.id} has lower bound {atpm.lower_bound}, so maintenance costs nothing and growth is "
                "overestimated. Set it to an organism-specific value (E. coli models use about 3.15 mmol/gDW/h)."
            ),
            entities=[EntityRef(kind="reaction", id=atpm.id, detail=atpm.build_reaction_string())],
            evidence={"bounds": list(atpm.bounds)},
            verify_with=["growth"],
            confidence="medium",
        )
