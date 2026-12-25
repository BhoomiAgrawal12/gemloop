"""Candidate corrections for an issue, each verified on a copy of the model before it is
offered. The agent chooses; the tool only guarantees that the stated effect is real."""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import ClassVar

import cobra
from cobra.flux_analysis.gapfilling import GapFiller as CobraGapFiller

from .checks.growth import HIGH_UPTAKE, GrowthAnalyzer
from .checks.media import MediaLibrary
from .feedback import Category, Issue, ProposedAction
from .model import ModelView
from .patches import AddAnnotation, AddReactionFromReference, SetBounds, SetMedium, SetStoichiometry, SetUptake
from .workspace import Workspace

log = logging.getLogger(__name__)

TYPICAL_ATPM = 3.15  # mmol/gDW/h, iJO1366/iAF1260 value; organism-specific in reality
TYPICAL_UPTAKE = 10.0


class FixProposer(ABC):
    """Generates unverified candidates for one family of issues."""

    categories: ClassVar[tuple[str, ...]]

    def __init__(self, model: cobra.Model, reference: cobra.Model | None, reference_name: str | None):
        self.model = model
        self.ref = reference
        self.ref_name = reference_name
        self.view = ModelView(model)

    @abstractmethod
    def candidates(self, issue: Issue) -> list[ProposedAction]: ...

    # shared evidence from the reference model -------------------------------------------

    def reference_reaction(self, rid: str) -> cobra.Reaction | None:
        return self.ref.reactions.get_by_id(rid) if self.ref is not None and rid in self.ref.reactions else None

    def reference_bounds(self, rid: str) -> ProposedAction | None:
        rr = self.reference_reaction(rid)
        if rr is None or rid not in self.model.reactions:
            return None
        r = self.model.reactions.get_by_id(rid)
        if rr.bounds == r.bounds or (rr.lower_bound >= 0) == (r.lower_bound >= 0):
            return None
        return ProposedAction(
            patches=[SetBounds(reaction_id=rid, lower_bound=rr.lower_bound, upper_bound=rr.upper_bound)],
            rationale=f"Reference {self.ref_name} constrains {rid} to {list(rr.bounds)} (here {list(r.bounds)}).",
            cost=0.5,
        )

    def reference_stoichiometry(self, rid: str) -> ProposedAction | None:
        rr = self.reference_reaction(rid)
        if rr is None or rid not in self.model.reactions or rr.check_mass_balance():
            return None
        if not all(m.id in self.model.metabolites for m in rr.metabolites):
            return None
        current = {m.id: c for m, c in self.model.reactions.get_by_id(rid).metabolites.items()}
        target = {m.id: c for m, c in rr.metabolites.items()}
        if current == target:
            return None
        return ProposedAction(
            patches=[SetStoichiometry(reaction_id=rid, metabolites=target)],
            rationale=f"Use the balanced stoichiometry of {rid} from {self.ref_name}.",
            cost=2.0,
        )


class CycleFixer(FixProposer):
    """Energy-generating cycles: break the cycle with the smallest directional change."""

    categories = (Category.EGC,)
    REFERENCE_CONFLICT = 3.0

    def candidates(self, issue):
        out: list[ProposedAction] = []
        disabled = set(issue.evidence.get("disabled_reactions_in_cycle", []))
        rows = issue.evidence.get("minimal_cycle") or issue.evidence.get("minimal_cycle_if_enabled") or []
        for row in rows:
            rid, flux = row["id"], row["cycle_flux"]
            if rid not in self.model.reactions or rid in disabled:
                continue
            out += [
                a
                for a in (
                    self.reference_bounds(rid),
                    self.reference_stoichiometry(rid) if row.get("imbalance") or self._proton_coupled(rid) else None,
                )
                if a
            ]
            out += [self._weigh_against_reference(a) for a in self._direction_options(self.model.reactions.get_by_id(rid), flux)]
        return out

    def _proton_coupled(self, rid: str) -> bool:
        return sum(1 for m in self.model.reactions.get_by_id(rid).metabolites if ModelView.base_id(m) == "h") >= 2

    def _weigh_against_reference(self, action: ProposedAction) -> ProposedAction:
        """Blocking a direction the curated reference keeps open is unlikely to be the real error."""
        patch = action.patches[0]
        rr = self.reference_reaction(patch.reaction_id)
        if rr is None:
            return action
        blocks_forward = rr.upper_bound > 0 and patch.upper_bound <= 0
        blocks_backward = rr.lower_bound < 0 and patch.lower_bound >= 0
        if blocks_forward or blocks_backward:
            action.cost += self.REFERENCE_CONFLICT
            action.rationale += f" Note: {self.ref_name} allows this direction ({list(rr.bounds)})."
        return action

    @staticmethod
    def _direction_options(r: cobra.Reaction, flux: float) -> list[ProposedAction]:
        if not r.lower_bound < 0 < r.upper_bound:
            return [
                ProposedAction(
                    patches=[SetBounds(reaction_id=r.id, lower_bound=0.0, upper_bound=0.0)],
                    rationale=f"{r.id} is irreversible but required by the cycle; block it (check whether it belongs in the model).",
                    cost=4.0,
                )
            ]
        forward_only = ProposedAction(
            patches=[SetBounds(reaction_id=r.id, lower_bound=0.0, upper_bound=r.upper_bound)],
            rationale=f"Make {r.id} irreversible in its written (forward) direction.",
            cost=1.0 if flux < 0 else 1.5,
        )
        if flux < 0:
            return [forward_only]
        backward_only = ProposedAction(
            patches=[SetBounds(reaction_id=r.id, lower_bound=r.lower_bound, upper_bound=0.0)],
            rationale=f"The cycle runs {r.id} forwards; allow only the reverse direction.",
            cost=1.0,
        )
        return [backward_only, forward_only]


class FreeLunchFixer(FixProposer):
    categories = (Category.FREE_LUNCH,)

    def candidates(self, issue):
        out = []
        for rid in issue.evidence.get("boundary_reactions_still_carrying_flux", []):
            if rid in self.model.reactions:
                r = self.model.reactions.get_by_id(rid)
                if ModelView.uptake_is_negative(r) and r.lower_bound < 0:
                    out.append(
                        ProposedAction(
                            patches=[SetBounds(reaction_id=rid, lower_bound=0.0, upper_bound=max(r.upper_bound, 0.0))],
                            rationale=f"{rid} lets metabolites enter even with uptakes closed; allow secretion only.",
                            cost=1.0,
                        )
                    )
        return out


class GapFiller(FixProposer):
    categories = (Category.NO_GROWTH,)

    INTEGER_THRESHOLD = 1e-9  # GLPK leaves needed indicators below COBRApy's default 1e-6

    class _Unvalidated(CobraGapFiller):
        """Every candidate is verified by gemloop's Verifier, so COBRApy's own check is skipped."""

        def validate(self, reactions):
            return True

    def candidates(self, issue):
        if self.ref is None:
            return []
        try:
            filler = self._Unvalidated(
                self.model,
                self.ref,
                lower_bound=0.05,
                demand_reactions=False,
                exchange_reactions=False,
                integer_threshold=self.INTEGER_THRESHOLD,
            )
            solutions = filler.fill(iterations=3)
        except Exception as exc:
            log.info("gap-filling failed: %s", exc)
            return []
        return [
            ProposedAction(
                patches=[AddReactionFromReference(reaction_id=r.id, reference=self.ref_name) for r in sol],
                rationale=f"Minimal gap-fill from {self.ref_name}: add {', '.join(r.id for r in sol)}.",
                cost=1.0 + len(sol),
            )
            for sol in solutions
            if sol
        ]


class GrowthRateFixer(FixProposer):
    categories = (Category.HIGH_GROWTH, Category.MAINTENANCE)

    def candidates(self, issue):
        out = self._maintenance()
        if issue.category == Category.HIGH_GROWTH:
            out += self._media()
            high = [u for u in issue.evidence.get("top_uptakes", []) if u["uptake"] > HIGH_UPTAKE]
            out += [
                ProposedAction(
                    patches=[SetUptake(exchange_id=u["exchange"], max_uptake=TYPICAL_UPTAKE)],
                    rationale=f"Uptake of {u['metabolite']} is {u['uptake']} mmol/gDW/h; cap it at {TYPICAL_UPTAKE}.",
                    cost=1.0,
                )
                for u in high
            ]
        return out

    def _maintenance(self) -> list[ProposedAction]:
        ngam = GrowthAnalyzer(self.model, self.view).maintenance()
        if not ngam:
            if self.reference_reaction("ATPM") is not None:
                return [
                    ProposedAction(
                        patches=[AddReactionFromReference(reaction_id="ATPM", reference=self.ref_name)],
                        rationale=f"Add the ATPM maintenance reaction from {self.ref_name}.",
                        cost=2.0,
                    )
                ]
            return []
        atpm = ngam[0]
        if atpm.lower_bound > 0:
            return []
        value, source = TYPICAL_ATPM, "typical E. coli value; organism-specific"
        rr = self.reference_reaction(atpm.id)
        if rr is not None and rr.lower_bound > 0:
            value, source = rr.lower_bound, f"value used in {self.ref_name}"
        return [
            ProposedAction(
                patches=[SetBounds(reaction_id=atpm.id, lower_bound=value, upper_bound=max(atpm.upper_bound, value))],
                rationale=f"Enforce ATP maintenance on {atpm.id}: lower bound {value} ({source}).",
                cost=1.0,
            )
        ]

    def _media(self) -> list[ProposedAction]:
        exchanges = self.view.boundary["exchange"]
        out = []
        if self.ref is not None:
            mapped = {k: float(v) for k, v in self.ref.medium.items() if k in exchanges}
            if mapped:
                out.append(
                    ProposedAction(
                        patches=[SetMedium(uptakes=mapped)],
                        rationale=f"Apply the default medium of {self.ref_name} ({len(mapped)} of {len(self.ref.medium)} components map to this model).",
                        cost=2.0,
                    )
                )
        for name in ("M9", "LB"):
            try:
                mapped = MediaLibrary.uptakes(name, exchanges)
            except Exception as exc:  # pragma: no cover - refineGEMs database missing
                log.info("refineGEMs media unavailable: %s", exc)
                break
            if mapped:
                out.append(
                    ProposedAction(
                        patches=[SetMedium(uptakes=mapped)],
                        rationale=f"Apply refineGEMs medium {name} ({len(mapped)} components, default uptake 10).",
                        cost=2.5,
                    )
                )
        return out


class AnnotationTransfer(FixProposer):
    categories = (Category.ANNOTATION,)
    KIND = {"metabolites": "metabolite", "reactions": "reaction", "genes": "gene"}

    def candidates(self, issue):
        if self.ref is None:
            return []
        component = issue.id.split(":", 1)[1]
        ref_container = getattr(self.ref, component)
        patches = []
        for obj in getattr(self.model, component):
            if set(obj.annotation) - {"sbo"} or obj.id not in ref_container:
                continue
            for ns, vals in ref_container.get_by_id(obj.id).annotation.items():
                if ns != "sbo":
                    patches.append(
                        AddAnnotation(
                            component=self.KIND[component],
                            component_id=obj.id,
                            namespace=ns,
                            values=[vals] if isinstance(vals, str) else list(vals),
                        )
                    )
        if not patches:
            return []
        n = len({p.component_id for p in patches})
        return [
            ProposedAction(
                patches=patches,
                rationale=f"Transfer cross-references for {n} {component} from {self.ref_name} (matched by identical id).",
                cost=0.5,
            )
        ]


class StoichiometryFixer(FixProposer):
    categories = (Category.IMBALANCE,)

    def candidates(self, issue):
        return [a for e in issue.entities if (a := self.reference_stoichiometry(e.id))]


class FixEngine:
    """Picks the proposer for an issue, verifies every candidate and ranks them."""

    PROPOSERS: ClassVar[tuple[type[FixProposer], ...]] = (
        CycleFixer,
        FreeLunchFixer,
        GapFiller,
        GrowthRateFixer,
        AnnotationTransfer,
        StoichiometryFixer,
    )
    VERDICT_RANK = {"improves": 0, "neutral": 1, "regresses": 2, "invalid": 3}

    def __init__(self, workspace: Workspace):
        self.ws = workspace

    def proposer_for(self, category: str) -> type[FixProposer] | None:
        return next((p for p in self.PROPOSERS if category in p.categories), None)

    def propose(self, model_id: str, issue: Issue, max_candidates: int = 5, reference: str | None = None) -> list[ProposedAction]:
        cls = self.proposer_for(issue.category)
        if cls is None:
            return []
        refs = self.ws.references
        name = reference or next(iter(refs), None)
        proposer = cls(self.ws.session(model_id).head.model, refs.get(name) if name else None, name)
        unique: dict[tuple, ProposedAction] = {}
        for c in proposer.candidates(issue):
            unique.setdefault(tuple(p.model_dump_json() for p in c.patches), c)
        ranked = list(unique.values())
        for c in ranked:
            c.verification = self.ws.verify(model_id, c.patches, issue.verify_with or None)
        ranked.sort(key=lambda c: self._rank(c, issue))
        return ranked[:max_candidates]

    def _rank(self, c: ProposedAction, issue: Issue) -> tuple:
        v = c.verification
        growth_dev = abs(1 - v.growth_ratio) if v.growth_ratio is not None else 0.5
        return (issue.id not in v.resolved, self.VERDICT_RANK[v.verdict], len(v.introduced), -len(v.resolved), c.cost, round(growth_dev, 2))
