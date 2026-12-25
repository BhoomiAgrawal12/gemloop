"""Typed model edits. Each patch validates itself against the model before changing it, so
an agent that invents an identifier gets a precise error instead of a silent no-op."""

from __future__ import annotations

from typing import Annotated, ClassVar, Literal

import cobra
from pydantic import BaseModel, Field, TypeAdapter

from .model import ModelView


class PatchError(ValueError):
    pass


class PatchBase(BaseModel):
    """A single edit. Subclasses declare a literal `op` field and implement `apply`."""

    def apply(self, model: cobra.Model, references: dict[str, cobra.Model]) -> str:
        raise NotImplementedError

    def describe(self) -> str:
        args = ", ".join(f"{k}={v}" for k, v in self.model_dump(exclude={"op"}).items())
        return f"{self.op}({args})"

    @staticmethod
    def reaction(model: cobra.Model, rid: str) -> cobra.Reaction:
        if rid not in model.reactions:
            close = [r.id for r in model.reactions if rid.lower() in r.id.lower()][:5]
            raise PatchError(f"reaction {rid!r} not in model" + (f"; did you mean {close}?" if close else ""))
        return model.reactions.get_by_id(rid)


class SetBounds(PatchBase):
    op: Literal["set_bounds"] = "set_bounds"
    reaction_id: str
    lower_bound: float
    upper_bound: float

    def apply(self, model, references):
        if self.lower_bound > self.upper_bound:
            raise PatchError(f"{self.reaction_id}: lower bound {self.lower_bound} > upper bound {self.upper_bound}")
        r = self.reaction(model, self.reaction_id)
        before = r.bounds
        r.bounds = (self.lower_bound, self.upper_bound)
        return f"{r.id}: bounds {before} -> {r.bounds}"


class SetUptake(PatchBase):
    """Maximum uptake through one exchange, as a positive number (orientation handled)."""

    op: Literal["set_uptake"] = "set_uptake"
    exchange_id: str
    max_uptake: float = Field(ge=0)

    def apply(self, model, references):
        r = self.reaction(model, self.exchange_id)
        before = r.bounds
        ModelView.set_max_uptake(r, self.max_uptake)
        return f"{r.id}: max uptake {self.max_uptake} (bounds {before} -> {r.bounds})"


class SetMedium(PatchBase):
    """Listed exchanges get the given maximum uptake; every other uptake is closed."""

    op: Literal["set_medium"] = "set_medium"
    uptakes: dict[str, float] = Field(description="{exchange_reaction_id: max uptake (positive)}")

    def apply(self, model, references):
        exchanges = ModelView(model).boundary["exchange"]
        unknown = [e for e in self.uptakes if e not in exchanges]
        if unknown:
            raise PatchError(f"not exchange reactions of this model: {unknown[:10]}")
        for rid in exchanges:
            ModelView.set_max_uptake(model.reactions.get_by_id(rid), self.uptakes.get(rid, 0.0))
        return f"medium set: {len(self.uptakes)} uptakes open, others closed"


class RemoveReaction(PatchBase):
    op: Literal["remove_reaction"] = "remove_reaction"
    reaction_id: str

    def apply(self, model, references):
        model.remove_reactions([self.reaction(model, self.reaction_id)], remove_orphans=True)
        return f"{self.reaction_id}: removed"


class AddReactionFromReference(PatchBase):
    op: Literal["add_reaction_from_reference"] = "add_reaction_from_reference"
    reaction_id: str
    reference: str = Field(description="Name of a loaded reference model, e.g. 'iJO1366'.")

    def apply(self, model, references):
        ref = references.get(self.reference)
        if ref is None:
            raise PatchError(f"reference model {self.reference!r} not loaded; available: {sorted(references)}")
        if self.reaction_id not in ref.reactions:
            raise PatchError(f"reaction {self.reaction_id!r} not in reference {self.reference!r}")
        if self.reaction_id in model.reactions:
            raise PatchError(f"reaction {self.reaction_id!r} already in model")
        src = ref.reactions.get_by_id(self.reaction_id)
        new = cobra.Reaction(src.id, name=src.name, lower_bound=src.lower_bound, upper_bound=src.upper_bound)
        model.add_reactions([new])
        new.add_metabolites(
            {(model.metabolites.get_by_id(m.id) if m.id in model.metabolites else m.copy()): c for m, c in src.metabolites.items()}
        )
        new.gene_reaction_rule = src.gene_reaction_rule
        new.annotation = dict(src.annotation)
        return f"{self.reaction_id}: added from {self.reference} ({new.build_reaction_string()})"


class SetStoichiometry(PatchBase):
    op: Literal["set_stoichiometry"] = "set_stoichiometry"
    reaction_id: str
    metabolites: dict[str, float] = Field(description="Complete new stoichiometry {metabolite_id: coefficient}.")

    def apply(self, model, references):
        r = self.reaction(model, self.reaction_id)
        missing = [m for m in self.metabolites if m not in model.metabolites]
        if missing:
            raise PatchError(f"metabolites not in model: {missing}")
        before = r.build_reaction_string()
        r.subtract_metabolites(r.metabolites, combine=True)
        r.add_metabolites({model.metabolites.get_by_id(m): c for m, c in self.metabolites.items()})
        return f"{r.id}: {before} -> {r.build_reaction_string()}"


class AddAnnotation(PatchBase):
    op: Literal["add_annotation"] = "add_annotation"
    component: Literal["metabolite", "reaction", "gene"]
    component_id: str
    namespace: str = Field(description="identifiers.org prefix, e.g. 'chebi', 'kegg.compound'.")
    values: list[str]

    def apply(self, model, references):
        container = {"metabolite": model.metabolites, "reaction": model.reactions, "gene": model.genes}[self.component]
        if self.component_id not in container:
            raise PatchError(f"{self.component} {self.component_id!r} not in model")
        obj = container.get_by_id(self.component_id)
        current = obj.annotation.get(self.namespace)
        values = [current] if isinstance(current, str) else list(current or [])
        values += [v for v in self.values if v not in values]
        obj.annotation[self.namespace] = values if len(values) > 1 else values[0]
        return f"{self.component} {self.component_id}: {self.namespace} += {self.values}"


Patch = Annotated[
    SetBounds | SetUptake | SetMedium | RemoveReaction | AddReactionFromReference | SetStoichiometry | AddAnnotation,
    Field(discriminator="op"),
]


class PatchSet:
    """Parse and apply a list of patches in order."""

    _adapter: ClassVar[TypeAdapter] = TypeAdapter(list[Patch])

    @classmethod
    def parse(cls, patches: list) -> list[PatchBase]:
        if patches and all(isinstance(p, PatchBase) for p in patches):
            return list(patches)
        return cls._adapter.validate_python([p.model_dump() if isinstance(p, PatchBase) else p for p in patches])

    @classmethod
    def apply(cls, model: cobra.Model, patches: list, references: dict[str, cobra.Model] | None = None) -> list[str]:
        return [p.apply(model, references or {}) for p in cls.parse(patches)]

    @classmethod
    def dump(cls, patches: list) -> list[dict]:
        return [p.model_dump() for p in cls.parse(patches)]
