"""Energy-generating cycle (EGC) detection after Fritzemeier et al. (2017).

For each energy couple a dissipation reaction is added, every boundary reaction is
closed and internal fluxes are scaled to unit bounds. If the dissipation reaction can
still carry flux, the network charges that energy metabolite from nothing.

The 15 dissipation reactions follow memote's `ENERGY_COUPLES` (MetaNetX ids below).
refineGEMs 2.0.0 ships the same list but builds GLU from D-glucose, runs DMMQL8
backwards and skips multi-id substances such as ammonia/ammonium; these definitions
avoid all three (see docs/upstream-notes.md).
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import cobra
from cobra.flux_analysis import pfba

from ..feedback import Category, CheckRun, EntityRef, Issue, Severity
from ..model import TOL, ModelLoader, ModelView
from .base import Check, CheckResult

log = logging.getLogger(__name__)

FRITZEMEIER = "Fritzemeier et al. 2017, PLoS Comput Biol 13(4): e1005494, doi:10.1371/journal.pcbi.1005494"
PROTON = "PROTON"


@dataclass(frozen=True)
class EnergyCouple:
    name: str
    stoich: tuple[tuple[tuple[str, ...], float], ...]  # (candidate BiGG base ids, coefficient); charged form first
    mnx: str  # MetaNetX id of the charged form (memote ENERGY_COUPLES key)

    @property
    def charged(self) -> tuple[str, ...]:
        return self.stoich[0][0]

    @classmethod
    def nucleotide(cls, x: str, mnx: str) -> EnergyCouple:
        return cls(f"{x.upper()}TP", (((f"{x}tp",), -1), (("h2o",), -1), ((f"{x}dp",), 1), (("pi",), 1), (("h",), 1)), mnx)

    @classmethod
    def redox(cls, name: str, reduced: str, oxidized: str, protons: int, mnx: str) -> EnergyCouple:
        return cls(name, (((reduced,), -1), ((oxidized,), 1), (("h",), protons)), mnx)


COUPLES: tuple[EnergyCouple, ...] = (
    EnergyCouple("ATP", ((("atp",), -1), (("h2o",), -1), (("adp",), 1), (("pi",), 1), (("h",), 1)), "MNXM3"),
    EnergyCouple.nucleotide("c", "MNXM63"),
    EnergyCouple.nucleotide("g", "MNXM51"),
    EnergyCouple.nucleotide("u", "MNXM121"),
    EnergyCouple.nucleotide("i", "MNXM423"),
    EnergyCouple.redox("NADH", "nadh", "nad", 1, "MNXM10"),
    EnergyCouple.redox("NADPH", "nadph", "nadp", 1, "MNXM6"),
    EnergyCouple.redox("FADH2", "fadh2", "fad", 2, "MNXM38"),
    EnergyCouple.redox("FMNH2", "fmnh2", "fmn", 2, "MNXM208"),
    EnergyCouple.redox("Q8H2", "q8h2", "q8", 2, "MNXM191"),
    EnergyCouple.redox("MQL8", "mql8", "mqn8", 2, "MNXM223"),
    EnergyCouple.redox("DMMQL8", "2dmmql8", "2dmmq8", 2, "MNXM558"),
    EnergyCouple("ACCOA", ((("accoa",), -1), (("h2o",), -1), (("ac",), 1), (("coa",), 1), (("h",), 1)), "MNXM21"),
    EnergyCouple("GLU", ((("glu__L", "glu_L"), -1), (("h2o",), -1), (("akg",), 1), (("nh4", "nh3"), 1), (("h",), 2)), "MNXM89557"),
)
ALL_TESTS = tuple(c.name for c in COUPLES) + (PROTON,)


@dataclass
class CycleHit:
    test: str
    flux: float
    cycle: dict[str, float]  # reaction id -> flux in the minimal cycle
    dissipation: str


class DissipationBuilder:
    """Resolves the metabolites of each dissipation reaction in a given model."""

    def __init__(self, view: ModelView):
        self.view = view
        self.cyto = view.cytosol
        self.bigg = view.metabolite_index(self.cyto)

    def build(self, test: str) -> tuple[dict[cobra.Metabolite, float] | None, str]:
        if test == PROTON:
            outer = self.view.outer
            h_in = self.bigg.get("h")
            h_out = self.view.metabolite_index(outer).get("h") if outer else None
            if h_in is None or h_out is None:
                return None, "no cytosolic and periplasmic/external proton"
            return {h_out: -1.0, h_in: 1.0}, f"{h_out.id} -> {h_in.id}"
        couple = next(c for c in COUPLES if c.name == test)
        stoich: dict[cobra.Metabolite, float] = {}
        for cands, coef in couple.stoich:
            met = next((self.bigg[c] for c in cands if c in self.bigg), None)
            if met is None and cands == couple.charged:
                met = self.view.metabolite_index(self.cyto, "metanetx").get(couple.mnx)
            if met is None:
                return None, f"missing {'/'.join(cands)} in compartment {self.cyto}"
            stoich[met] = stoich.get(met, 0.0) + coef
        return stoich, "ok"


class EGCDetector:
    """Runs the dissipation tests on one model.

    mode="constrained" keeps the directions the model allows (a reaction fixed to (0, 0)
    stays off, a backward-only reaction stays backward-only).
    mode="structural" reproduces memote/refineGEMs: bounds come from reversibility only,
    so reactions the curators switched off are switched back on.
    """

    def __init__(self, model: cobra.Model, view: ModelView | None = None):
        self.model = model
        self.view = view or ModelView(model)

    def _close_and_scale(self, mode: str) -> None:
        for r in self.model.reactions:
            if r.id in self.view.all_boundary:
                r.bounds = (0.0, 0.0)
            elif mode == "structural":
                r.bounds = (-1.0, 1.0) if r.reversibility else (0.0, 1.0)
            else:
                r.bounds = ModelView.unit_bounds(r)

    def detect(
        self, tests: tuple[str, ...] = ALL_TESTS, minimal_cycle: bool = True, mode: str = "constrained"
    ) -> tuple[list[CycleHit], dict[str, str]]:
        builder = DissipationBuilder(self.view)
        hits: list[CycleHit] = []
        skipped: dict[str, str] = {}
        with self.model as m:
            self._close_and_scale(mode)
            for test in tests:
                stoich, why = builder.build(test)
                if stoich is None:
                    skipped[test] = why
                    continue
                with m:
                    rxn = cobra.Reaction(f"GEMLOOP_DISSI_{test}", lower_bound=0.0, upper_bound=1.0)
                    m.add_reactions([rxn])
                    rxn.add_metabolites(stoich)
                    m.objective = rxn
                    value = m.slim_optimize(error_value=0.0)
                    if value > TOL:
                        hits.append(
                            CycleHit(
                                test,
                                round(float(value), 6),
                                self._minimal_cycle(m, rxn) if minimal_cycle else {},
                                rxn.build_reaction_string(),
                            )
                        )
        return hits, skipped

    @staticmethod
    def _minimal_cycle(model: cobra.Model, dissipation: cobra.Reaction) -> dict[str, float]:
        try:
            sol = pfba(model, fraction_of_optimum=1.0)
        except Exception as exc:  # pragma: no cover - solver specific
            log.debug("pFBA failed: %s", exc)
            return {}
        return {k: round(float(v), 6) for k, v in sol.fluxes.items() if abs(v) > TOL and k != dissipation.id}

    def positive_tests(self, mode: str = "constrained") -> set[str]:
        return {h.test for h in self.detect(minimal_cycle=False, mode=mode)[0]}


class CrossChecker:
    """Independent EGC detection with memote or refineGEMs, for agreement reporting."""

    @staticmethod
    def detect(model: cobra.Model, engine: str) -> set[str]:
        if engine == "refinegems":
            from refinegems.classes.egcs import EGCSolver

            logging.getLogger("refinegems").setLevel(logging.ERROR)
            return set(EGCSolver().find_egcs(model))
        if engine == "memote":
            from memote.support.consistency import detect_energy_generating_cycles

            # memote calls any objective > 0.0 a cycle (no tolerance); a warm-started GLPK basis
            # can return ~1e-18 there, so every test gets a fresh solver.
            found = set()
            for c in COUPLES:
                try:
                    if detect_energy_generating_cycles(ModelLoader.fresh_copy(model), c.mnx):
                        found.add(c.name)
                except Exception:
                    continue  # memote needs MetaNetX annotations to find the metabolites
            return found
        raise ValueError(f"unknown engine {engine}")


class EGCCheck(Check):
    name = "egc"

    def evaluate(self, model, view):
        detector = EGCDetector(model, view)
        hits, skipped = detector.detect(minimal_cycle=not self.options.fast)
        issues = [self._cycle_issue(model, h, hits) for h in hits]
        result = CheckResult(extra={"skipped_tests": skipped})
        disabled = {r.id for r in model.reactions if r.bounds == (0.0, 0.0)}
        if self.options.structural_egc and disabled:
            t0 = time.time()
            found = {h.test for h in hits}
            s_hits, _ = detector.detect(minimal_cycle=not self.options.fast, mode="structural")
            issues += [i for h in s_hits if h.test not in found and (i := self._masked_issue(model, h, disabled))]
            result.runs.append(CheckRun(name="egc-structural", engine="gemloop", seconds=time.time() - t0))
        for engine in () if self.options.fast else self.options.cross_check:
            t0 = time.time()
            try:
                found = CrossChecker.detect(model, engine)
                result.extra[f"{engine}_detected"] = sorted(found)
                for i in issues:
                    i.evidence[f"{engine}_reports_this_test"] = i.id.split(":", 1)[1] in found
                result.runs.append(CheckRun(name="egc", engine=engine, seconds=time.time() - t0))
            except Exception as exc:
                result.runs.append(CheckRun(name="egc", engine=engine, seconds=time.time() - t0, status="error", message=str(exc)[:200]))
        for i in issues:
            i.evidence["tests_skipped_for_model"] = skipped
        result.issues = issues
        return result

    @staticmethod
    def _cycle_rows(model: cobra.Model, hit: CycleHit) -> list[dict]:
        return [ModelView.summarize(model.reactions.get_by_id(r)) | {"cycle_flux": f} for r, f in hit.cycle.items() if r in model.reactions]

    def _cycle_issue(self, model: cobra.Model, hit: CycleHit, all_hits: list[CycleHit]) -> Issue:
        rows = self._cycle_rows(model, hit)
        imbalanced = [r["id"] for r in rows if r["imbalance"]]
        reversible = [r["id"] for r in rows if r["reversible"]]
        related = sorted(h.test for h in all_hits if h.test != hit.test and set(h.cycle) & set(hit.cycle))
        hint = ""
        if imbalanced:
            hint = f" Reactions {', '.join(imbalanced)} are mass/charge imbalanced and are likely causes."
        elif reversible:
            hint = " Wrong reversibility of a cycle reaction is the most common cause."
        return Issue(
            id=f"EGC:{hit.test}",
            category=Category.EGC,
            severity=Severity.CRITICAL,
            title=f"Energy-generating cycle charges {hit.test} without any nutrient uptake",
            summary=(
                f"With all uptakes closed the network still regenerates {hit.test} "
                f"(dissipation flux {hit.flux:g} on unit bounds) through {len(hit.cycle)} reactions.{hint}"
            ),
            entities=[EntityRef(kind="reaction", id=r["id"], detail=r["equation"]) for r in rows],
            evidence={
                "dissipation_reaction": hit.dissipation,
                "dissipation_flux_unit_bounds": hit.flux,
                "minimal_cycle": rows,
                "imbalanced_cycle_reactions": imbalanced,
                "reversible_cycle_reactions": reversible,
                "shares_reactions_with": related,
                "method": "boundaries closed, internal bounds scaled to unit size, maximise dissipation, pFBA for minimal cycle",
            },
            verify_with=["egc"],
            references=[FRITZEMEIER],
        )

    def _masked_issue(self, model: cobra.Model, hit: CycleHit, disabled: set[str]) -> Issue | None:
        holding = sorted(set(hit.cycle) & disabled)
        if hit.cycle and not holding:
            return None
        rows = self._cycle_rows(model, hit)
        return Issue(
            id=f"EGC-MASKED:{hit.test}",
            category=Category.EGC,
            severity=Severity.MAJOR,
            title=f"{hit.test} energy-generating cycle is masked only by disabled reactions",
            summary=(
                f"No {hit.test} cycle under the model's current constraints, but re-enabling "
                f"{', '.join(holding) or 'reactions fixed to 0'} creates one. memote and refineGEMs relax these "
                "bounds and will report this cycle."
            ),
            entities=[EntityRef(kind="reaction", id=r["id"], detail=r["equation"]) for r in rows],
            evidence={
                "disabled_reactions_in_cycle": holding,
                "minimal_cycle_if_enabled": rows,
                "dissipation_flux_unit_bounds": hit.flux,
                "interpretation": (
                    "The zero bounds are load-bearing: a condition-specific model that enables these reactions "
                    "inherits the cycle. Fixing the cycle structurally (reversibility of the other cycle "
                    "reactions) is more robust than relying on the knockout."
                ),
            },
            verify_with=["egc"],
            confidence="medium",
            references=[FRITZEMEIER],
        )
