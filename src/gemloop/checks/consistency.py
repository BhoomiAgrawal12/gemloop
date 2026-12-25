"""Mass and charge balance of internal reactions."""

from __future__ import annotations

import cobra

from ..feedback import Category, EntityRef, Issue, Severity
from ..model import ModelView
from .base import Check, CheckResult

GROUP_LIMIT = 15  # above this many reactions of one kind, report one grouped issue


class BalanceCheck(Check):
    name = "consistency"

    @staticmethod
    def imbalanced(model: cobra.Model, view: ModelView) -> dict[str, dict]:
        skip = view.all_boundary | {r.id for r in view.biomass}
        skip |= {r.id for r in model.reactions if r.id.upper().startswith(("ATPM", "NGAM"))}
        out = {}
        for r in model.reactions:
            if r.id in skip or any(not m.formula for m in r.metabolites):
                continue
            bal = r.check_mass_balance()
            if bal:
                out[r.id] = {k: round(v, 3) for k, v in bal.items()}
        return out

    def evaluate(self, model, view):
        all_bad = self.imbalanced(model, view)
        mass = {k: v for k, v in all_bad.items() if set(v) != {"charge"}}
        charge = {k: v for k, v in all_bad.items() if set(v) == {"charge"}}
        issues: list[Issue] = []
        if len(charge) > GROUP_LIMIT:
            uncharged = sum(1 for m in model.metabolites if not m.charge)
            issues.append(
                self._group(
                    "IMBALANCE:CHARGE",
                    charge,
                    "charge-imbalanced only",
                    f"These reactions balance by elements but not by charge; {uncharged} of {len(model.metabolites)} metabolites "
                    "have charge 0 or none, so most probably reflect missing charges (common in drafts), not wrong stoichiometry.",
                    confidence="low",
                )
            )
        else:
            mass.update(charge)
        if len(mass) > GROUP_LIMIT:
            issues.append(
                self._group(
                    "IMBALANCE:MANY", mass, "mass or charge imbalanced", "Prioritise those that appear in energy-generating cycles."
                )
            )
        else:
            issues += [self._single(model.reactions.get_by_id(rid), bal) for rid, bal in mass.items()]
        return CheckResult(issues=issues, extra={"n_imbalanced": len(all_bad), "n_charge_only": len(charge)})

    @staticmethod
    def _single(r: cobra.Reaction, bal: dict) -> Issue:
        only_charge = set(bal) == {"charge"}
        return Issue(
            id=f"IMBALANCE:{r.id}",
            category=Category.IMBALANCE,
            severity=Severity.MODERATE,
            title=f"{r.id} is {'charge' if only_charge else 'mass'}-imbalanced",
            summary=f"{r.id} ({r.build_reaction_string()}) does not balance: {bal}.",
            entities=[EntityRef(kind="reaction", id=r.id, detail=r.build_reaction_string())],
            evidence={"imbalance": bal, "equation": r.build_reaction_string(), "bounds": list(r.bounds)},
            verify_with=["consistency"],
            confidence="medium" if only_charge else "high",
        )

    @staticmethod
    def _group(issue_id: str, rows: dict, what: str, advice: str, confidence: str = "high") -> Issue:
        return Issue(
            id=issue_id,
            category=Category.IMBALANCE,
            severity=Severity.MODERATE,
            title=f"{len(rows)} internal reactions are {what}",
            summary=advice,
            entities=[EntityRef(kind="reaction", id=k) for k in list(rows)[:30]],
            evidence={"count": len(rows), "examples": dict(list(rows.items())[:40])},
            verify_with=["consistency"],
            confidence=confidence,
        )
