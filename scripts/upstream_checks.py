"""Reproduce the upstream findings described in docs/upstream-notes.md.

    uv run python scripts/upstream_checks.py [--draft path/to/carveme_draft.xml.gz]

Nothing installed is modified: refineGEMs fixes are tried on a temporary copy of its database
and by swapping definitions in memory.
"""

from __future__ import annotations

import argparse
import copy
import logging
import shutil
import sqlite3
import tempfile
import warnings
from pathlib import Path

import cobra

warnings.filterwarnings("ignore")
logging.disable(logging.WARNING)

from refinegems.classes import egcs  # noqa: E402
from refinegems.classes import medium as rg_medium  # noqa: E402
from refinegems.utility import io as rg_io  # noqa: E402

from gemloop.model import ModelLoader  # noqa: E402


class Finding:
    title = ""

    def run(self) -> list[str]:
        raise NotImplementedError

    def report(self) -> None:
        print(f"\n## {self.title}")
        for line in self.run():
            print(f"  {line}")


class RefineGemsDissipation(Finding):
    """GLU built from D-glucose, DMMQL8 reversed, first-candidate-only id matching."""

    title = "refineGEMs 2.0.0 EGC dissipation reactions (GLU, DMMQL8, ammonia/ammonium)"

    FIXED = {
        "GLU": {"L-Glutamate": -1, "Water [H2O]": -1, "2-Oxoglutarate [Oxoglutaric acid]": 1, "Ammonia": 1, "Hydrogen [H(+)]": 2},
        "DMMQL8": {"2-Demethylmenaquinol-8": -1, "Hydrogen [H(+)]": 2, "2-Demethylmenaquinone-8": 1},
    }

    def __init__(self):
        self.original_table = copy.deepcopy(egcs.DISSIPATION_RXNS)
        self.original_check = egcs.EGCSolver.check_metab_integration
        self.original_db = rg_medium.PATH_TO_DB

    @staticmethod
    def check_all_candidates(self, metabolites, model, metab_info, namespace="BiGG", compartment=["c", "e"]):  # noqa: B006
        """Same contract as refineGEMs' check_metab_integration, but tries every candidate id."""
        c1 = {m.id for m in model.metabolites if m.compartment == compartment[0]}
        c2 = {m.id for m in model.metabolites if m.compartment == compartment[1]}
        table, found = metab_info.substance_table, {}
        for meta in metabolites:
            rows = table[table["name"] == meta]
            ids = list(rows[rows["db_type"].str.contains(namespace)]["db_id"])
            if len(metabolites) == 2:
                hit = next((i for i in ids if f"{i}_{compartment[1]}" in c2 and f"{i}_{compartment[0]}" in c1), None)
                return (
                    None
                    if hit is None
                    else {
                        f"{hit}_{compartment[1]}": metabolites["Hydrogen [H(+)] transported"],
                        f"{hit}_{compartment[0]}": metabolites["Hydrogen [H(+)]"],
                    }
                )
            hit = next((f"{i}_{compartment[0]}" for i in ids if f"{i}_{compartment[0]}" in c1), None)
            if hit is None:
                return None
            found[hit] = metabolites[meta]
        return found

    def _patched_db(self, folder: Path) -> Path:
        db = folder / "data.db"
        shutil.copy(self.original_db, db)
        with sqlite3.connect(db) as con:
            (subset,) = con.execute("select id from subset where name='DiReM'").fetchone()
            (glc,) = con.execute("select id from substance where name='D-Glucose'").fetchone()
            (glu,) = con.execute("select id from substance where name='L-Glutamate'").fetchone()
            con.execute("update subset2substance set substance_id=? where subset_id=? and substance_id=?", (glu, subset, glc))
        return db

    def _use(self, fixed: bool, db: Path | None) -> None:
        egcs.DISSIPATION_RXNS.clear()
        egcs.DISSIPATION_RXNS.update(self.original_table | (self.FIXED if fixed else {}))
        egcs.EGCSolver.check_metab_integration = self.check_all_candidates if fixed else self.original_check
        rg_medium.PATH_TO_DB = rg_io.PATH_TO_DB = db if fixed else self.original_db

    @staticmethod
    def _probe(model: cobra.Model) -> tuple[list[str], dict[str, str]]:
        solver = egcs.EGCSolver()
        with model as m:
            solver.add_DISSIPATIONRXNS(m)
            built = {
                r.id: f"{r.build_reaction_string()} {r.check_mass_balance() or 'balanced'}"
                for r in m.reactions
                if r.id in ("DISSI_GLU", "DISSI_DMMQL8")
            }
        return solver.find_egcs(model), built

    @staticmethod
    def with_glutamate_cycle(model: cobra.Model) -> cobra.Model:
        m = model.copy()
        rxn = cobra.Reaction("FAKE_GLU_SYNTH", lower_bound=0, upper_bound=1000)
        m.add_reactions([rxn])
        rxn.add_metabolites({"akg_c": -1, "nh4_c": -1, "h_c": -2, "glu__L_c": 1, "h2o_c": 1})
        return m

    def run(self):
        lines = []
        models = {name: ModelLoader.load(name) for name in ("textbook", "iJO1366", "salmonella")}
        models["textbook + injected glutamate cycle"] = self.with_glutamate_cycle(models["textbook"])
        with tempfile.TemporaryDirectory() as tmp:
            db = self._patched_db(Path(tmp))
            for name, model in models.items():
                for fixed in (False, True):
                    self._use(fixed, db)
                    found, built = self._probe(model)
                    label = "fixed" if fixed else "2.0.0"
                    lines.append(f"{name:38s} [{label}] GLU detected={'GLU' in found!s:5s} EGCs={found}")
                    for rid, text in built.items():
                        lines.append(f"{'':38s}   {rid}: {text}")
            self._use(False, None)
        return lines


class RefineGemsOnCarveMe(Finding):
    title = "refineGEMs EGC tests on a CarveMe draft (compartments C_c / C_e)"

    def __init__(self, draft: str | None):
        self.draft = draft

    def run(self):
        if not self.draft:
            return ["skipped: pass --draft path/to/carveme_draft.xml(.gz)"]
        model = ModelLoader.load(self.draft)
        solver = egcs.EGCSolver()
        with model as m:
            solver.add_DISSIPATIONRXNS(m)
            n = sum(r.id.startswith("DISSI_") for r in m.reactions)
        return [
            f"compartments {sorted(model.compartments)}",
            f"dissipation reactions built: {n} of 15",
            f"find_egcs result: {solver.find_egcs(model)} (empty because no test was built)",
        ]


class MemoteWarmStart(Finding):
    title = "memote EGC test: no tolerance, result depends on solver warm start"

    def __init__(self, draft: str | None):
        self.draft = draft

    def run(self):
        from memote.support.consistency import detect_energy_generating_cycles

        if not self.draft:
            return ["skipped: pass --draft path/to/carveme_draft.xml(.gz)"]
        fresh = ModelLoader.load(self.draft)
        warm = ModelLoader.load(self.draft)
        warm.slim_optimize()
        return [
            f"fresh model, NADH test: {len(detect_energy_generating_cycles(fresh.copy(), 'MNXM10'))} reactions in 'cycle'",
            f"after one optimize(), NADH test: {len(detect_energy_generating_cycles(warm.copy(), 'MNXM10'))} reactions in 'cycle'",
            f"clean solver (JSON round trip): {len(detect_energy_generating_cycles(ModelLoader.fresh_copy(warm), 'MNXM10'))} reactions",
        ]


class BoundRelaxation(Finding):
    title = "memote/refineGEMs relax reactions fixed to (0, 0) before EGC tests (iJO1366)"

    def run(self):
        from gemloop.checks import EGCDetector

        model = ModelLoader.load("iJO1366")
        disabled = sorted(r.id for r in model.reactions if r.bounds == (0.0, 0.0))
        detector = EGCDetector(model)
        return [
            f"reactions fixed to (0, 0): {disabled}",
            f"refineGEMs find_egcs: {sorted(egcs.EGCSolver().find_egcs(model))}",
            f"gemloop, model constraints: {sorted(detector.positive_tests())}",
            f"gemloop, structural (bounds from reversibility): {sorted(detector.positive_tests('structural'))}",
        ]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--draft", help="CarveMe draft model for the compartment and warm-start findings")
    args = ap.parse_args()
    for finding in (RefineGemsDissipation(), RefineGemsOnCarveMe(args.draft), MemoteWarmStart(args.draft), BoundRelaxation()):
        finding.report()


if __name__ == "__main__":
    main()
