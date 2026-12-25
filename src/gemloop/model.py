"""Loading, saving and introspecting COBRApy models.

`ModelView` is the single place that knows how to read a model: boundary reactions,
compartments, id conventions (BiGG `atp_c`, CarveMe compartments `C_c`), uptake
orientation and the objective. Every check, patch and fix goes through it.
"""

from __future__ import annotations

import gzip
import logging
import tempfile
from functools import cached_property
from pathlib import Path

import cobra
from cobra.medium import find_boundary_types

logging.getLogger("cobra").setLevel(logging.ERROR)

TOL = 1e-6


class ModelLoader:
    """Reads and writes SBML (plain or gzipped), JSON, YAML and MAT, plus COBRApy's bundled models."""

    BUNDLED = frozenset({"textbook", "iJO1366", "salmonella", "e_coli_core"})

    @classmethod
    def load(cls, source: str) -> cobra.Model:
        if source in cls.BUNDLED:
            return cobra.io.load_model("textbook" if source == "e_coli_core" else source)
        path = Path(source)
        if not path.exists():
            raise FileNotFoundError(f"No model file at {source!r} and not a bundled model {sorted(cls.BUNDLED)}")
        name = path.name.lower()
        if name.endswith((".xml.gz", ".sbml.gz")):
            with gzip.open(path, "rb") as fh, tempfile.NamedTemporaryFile(suffix=".xml") as tmp:
                tmp.write(fh.read())
                tmp.flush()
                return cobra.io.read_sbml_model(tmp.name)
        readers = {
            (".xml", ".sbml"): lambda p: cobra.io.read_sbml_model(p),
            (".json",): cobra.io.load_json_model,
            (".yml", ".yaml"): cobra.io.load_yaml_model,
            (".mat",): cobra.io.load_matlab_model,
        }
        for suffixes, reader in readers.items():
            if name.endswith(suffixes):
                return reader(str(path))
        raise ValueError(f"Unsupported model format: {path.suffix}")

    @staticmethod
    def save(model: cobra.Model, path: str | Path) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix == ".json":
            cobra.io.save_json_model(model, str(path))
        else:
            cobra.io.write_sbml_model(model, str(path))
        return path

    @staticmethod
    def fresh_copy(model: cobra.Model) -> cobra.Model:
        """Copy with a brand-new solver (no warm-start basis carried over)."""
        return cobra.io.from_json(cobra.io.to_json(model))


class ModelView:
    """Read-only helpers over one model. Cheap to create; create a new one after structural edits."""

    def __init__(self, model: cobra.Model):
        self.model = model

    # ------------------------------------------------------------------ identifiers

    @staticmethod
    def base_id(met: cobra.Metabolite | str) -> str:
        """'atp_c' -> 'atp' (BiGG-style id without compartment suffix)."""
        mid = met if isinstance(met, str) else met.id
        return mid.rsplit("_", 1)[0] if "_" in mid else mid

    def find_compartment(self, short: str, names: tuple[str, ...]) -> str | None:
        """Compartment id for a role, tolerating CarveMe ids ('C_c') and named compartments."""
        comps = self.model.compartments
        if short in comps:
            return short
        for cid in comps:
            if cid.lower().endswith(f"_{short}"):
                return cid
        for cid, name in comps.items():
            if any(n in (name or "").lower() for n in names):
                return cid
        return None

    @cached_property
    def cytosol(self) -> str:
        found = self.find_compartment("c", ("cytosol", "cytoplasm"))
        if found:
            return found
        counts: dict[str, int] = {}
        for m in self.model.metabolites:
            counts[m.compartment] = counts.get(m.compartment, 0) + 1
        return max(counts, key=counts.get) if counts else "c"

    @cached_property
    def outer(self) -> str | None:
        return self.find_compartment("p", ("periplasm",)) or self.find_compartment("e", ("extracellular", "external"))

    def suffix(self, comp: str) -> str:
        """Id suffix used for metabolites in `comp` (CarveMe: compartment 'C_c', ids '*_c')."""
        counts: dict[str, int] = {}
        for m in self.model.metabolites:
            if m.compartment == comp and "_" in m.id:
                sfx = m.id.rsplit("_", 1)[1]
                counts[sfx] = counts.get(sfx, 0) + 1
        return max(counts, key=counts.get) if counts else comp

    def metabolite_index(self, comp: str, namespace: str = "bigg") -> dict[str, cobra.Metabolite]:
        """Map BiGG base ids (or MetaNetX ids with namespace='metanetx') to metabolites in `comp`."""
        key = "metanetx.chemical" if namespace == "metanetx" else "bigg.metabolite"
        sfx = f"_{self.suffix(comp)}"
        idx: dict[str, cobra.Metabolite] = {}
        for m in self.model.metabolites:
            if m.compartment != comp:
                continue
            if namespace == "bigg" and m.id.endswith(sfx):
                idx.setdefault(m.id[: -len(sfx)], m)
            ann = m.annotation.get(key)
            for a in [ann] if isinstance(ann, str) else ann or []:
                idx.setdefault(a, m)
        return idx

    # ------------------------------------------------------------------ reactions

    @cached_property
    def boundary(self) -> dict[str, frozenset[str]]:
        """Exchange, demand and sink ids; falls back to `reaction.boundary` for unusual drafts."""
        out: dict[str, set[str]] = {}
        for kind in ("exchange", "demand", "sink"):
            try:
                out[kind] = {r.id for r in find_boundary_types(self.model, kind)}
            except Exception:
                out[kind] = set()
        known = set().union(*out.values())
        out["exchange"] |= {r.id for r in self.model.boundary if r.id not in known}
        return {k: frozenset(v) for k, v in out.items()}

    @cached_property
    def all_boundary(self) -> frozenset[str]:
        return frozenset().union(*self.boundary.values())

    @cached_property
    def biomass(self) -> list[cobra.Reaction]:
        objective = [r for r in self.model.reactions if r.objective_coefficient != 0]
        named = [r for r in self.model.reactions if "biomass" in r.id.lower() or "growth" in r.id.lower()]
        seen, out = set(), []
        for r in objective + named:
            if r.id not in seen:
                seen.add(r.id)
                out.append(r)
        return out

    def internal_reactions(self) -> list[cobra.Reaction]:
        skip = self.all_boundary | {r.id for r in self.biomass}
        return [r for r in self.model.reactions if r.id not in skip]

    def uptake_reactions(self) -> list[cobra.Reaction]:
        ids = self.boundary["exchange"] | self.boundary["sink"]
        return [self.model.reactions.get_by_id(i) for i in ids]

    # ------------------------------------------------------------------ uptake orientation

    @staticmethod
    def uptake_is_negative(rxn: cobra.Reaction) -> bool:
        """True for the usual 'X_e <=>' exchange orientation, where uptake is negative flux."""
        return sum(rxn.metabolites.values()) <= 0

    @classmethod
    def set_max_uptake(cls, rxn: cobra.Reaction, value: float) -> None:
        if cls.uptake_is_negative(rxn):
            rxn.lower_bound = -value
        else:
            rxn.upper_bound = value

    @classmethod
    def uptake_flux(cls, rxn: cobra.Reaction, flux: float) -> float:
        """Positive number = the metabolite is taken up."""
        return -flux if cls.uptake_is_negative(rxn) else flux

    # ------------------------------------------------------------------ objective & summaries

    def objective(self) -> float | None:
        """Objective value; 0.0 when infeasible, None when the model has no objective."""
        if not any(r.objective_coefficient for r in self.model.reactions):
            return None
        value = self.model.slim_optimize(error_value=float("nan"))
        return 0.0 if value != value else float(value)

    @staticmethod
    def unit_bounds(rxn: cobra.Reaction) -> tuple[float, float]:
        """Bounds scaled to unit size, keeping only the directions the model allows."""
        return (-1.0 if rxn.lower_bound < 0 else 0.0, 1.0 if rxn.upper_bound > 0 else 0.0)

    @staticmethod
    def summarize(rxn: cobra.Reaction) -> dict:
        return {
            "id": rxn.id,
            "name": rxn.name,
            "equation": rxn.build_reaction_string(),
            "bounds": [rxn.lower_bound, rxn.upper_bound],
            "reversible": rxn.reversibility,
            "gpr": rxn.gene_reaction_rule or None,
            "imbalance": {k: round(v, 3) for k, v in (rxn.check_mass_balance() or {}).items()},
        }
