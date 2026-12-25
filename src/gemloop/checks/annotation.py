"""Annotation coverage and identifier format, using memote's MIRIAM-aware helpers."""

from __future__ import annotations

import warnings

import cobra

from ..feedback import Category, EntityRef, Issue, Severity
from .base import Check, CheckResult

KEY_NAMESPACES = {
    "metabolites": ("metanetx.chemical", "chebi", "kegg.compound", "bigg.metabolite", "inchikey"),
    "reactions": ("metanetx.reaction", "ec-code", "kegg.reaction", "rhea", "bigg.reaction"),
    "genes": ("ncbiprotein", "uniprot", "ncbigene", "refseq", "kegg.genes"),
}
SINGULAR = {"metabolites": "metabolite", "reactions": "reaction", "genes": "gene"}
MIN_ANY = 0.95  # share of components that should carry at least one cross-reference
MIN_NAMESPACE = 0.50  # share that should carry each key cross-reference
FORMAT_LIMIT = 0.02  # tolerated share of malformed identifiers


class AnnotationCheck(Check):
    name = "annotation"
    engine = "memote"

    @staticmethod
    def elements(model: cobra.Model, component: str):
        return getattr(model, component)

    @classmethod
    def coverage(cls, model: cobra.Model, component: str) -> dict:
        from memote.support.annotation import generate_component_annotation_overview

        elements = cls.elements(model, component)
        n = len(elements)
        if n == 0:
            return {"n": 0}
        bare = [e for e in elements if not (set(e.annotation) - {"sbo"})]  # SBO terms are not cross-references
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            per_ns = {ns: 1 - len(generate_component_annotation_overview(elements, ns)) / n for ns in KEY_NAMESPACES[component]}
        return {
            "n": n,
            "with_any_annotation": round(1 - len(bare) / n, 3),
            "n_without_annotation": len(bare),
            "without_annotation_examples": [e.id for e in bare[:25]],
            "namespace_coverage": {k: round(v, 3) for k, v in per_ns.items()},
            "sbo_coverage": round(sum(1 for e in elements if "sbo" in e.annotation) / n, 3),
        }

    @classmethod
    def malformed(cls, model: cobra.Model, component: str) -> dict[str, list[str]]:
        from memote.support.annotation import generate_component_annotation_miriam_match

        out: dict[str, list[str]] = {}
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for ns in KEY_NAMESPACES[component]:
                try:
                    bad = generate_component_annotation_miriam_match(cls.elements(model, component), component, ns)
                except (KeyError, ValueError):
                    continue
                if bad:
                    out[ns] = [e.id for e in bad]
        return out

    def evaluate(self, model, view):
        issues: list[Issue] = []
        extra: dict = {}
        for component in KEY_NAMESPACES:
            cov = self.coverage(model, component)
            extra[f"{component}_coverage"] = cov
            if not cov.get("n"):
                continue
            all_weak = all(v < MIN_NAMESPACE for v in cov["namespace_coverage"].values())
            if cov["with_any_annotation"] < MIN_ANY or all_weak:
                issues.append(
                    Issue(
                        id=f"ANNOT:{component}",
                        category=Category.ANNOTATION,
                        severity=Severity.MODERATE,
                        title=f"{cov['n_without_annotation']} of {cov['n']} {component} have no cross-references",
                        summary=(
                            f"Only {cov['with_any_annotation']:.0%} of {component} carry a database cross-reference, so they "
                            "cannot be reliably identified or linked. Transfer annotations from a reference model or map via MetaNetX/BiGG."
                        ),
                        entities=[EntityRef(kind=SINGULAR[component], id=i) for i in cov["without_annotation_examples"]],
                        evidence=cov,
                        verify_with=["annotation"],
                    )
                )
            for ns, ids in self.malformed(model, component).items():
                if len(ids) / cov["n"] > FORMAT_LIMIT:
                    issues.append(
                        Issue(
                            id=f"ANNOT-FORMAT:{component}:{ns}",
                            category=Category.ANNOTATION_FORMAT,
                            severity=Severity.MODERATE,
                            title=f"{len(ids)} {component} have malformed {ns} identifiers",
                            summary=f"{ns} values do not match the identifiers.org pattern for {len(ids)} {component}.",
                            entities=[EntityRef(kind=SINGULAR[component], id=i) for i in ids[:25]],
                            evidence={"namespace": ns, "count": len(ids), "examples": ids[:25]},
                            verify_with=["annotation"],
                        )
                    )
        return CheckResult(issues=issues, extra=extra)
