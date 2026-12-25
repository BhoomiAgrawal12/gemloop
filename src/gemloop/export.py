"""Export the reactions behind an issue as a small bipartite network for Cytoscape."""

from __future__ import annotations

import json
from pathlib import Path
from xml.sax.saxutils import escape

import cobra

from .feedback import Issue
from .model import ModelView


class IssueNetwork:
    """Reaction/metabolite graph of one issue, drawn in the direction the cycle runs."""

    CURRENCY = frozenset({"h", "h2o", "pi", "ppi", "co2", "nh4", "o2"})  # kept, flagged so a style can hide them
    FORMATS = ("cyjs", "graphml", "sif")

    def __init__(self, model: cobra.Model, issue: Issue):
        self.issue = issue
        self.nodes: dict[str, dict] = {}
        self.edges: list[dict] = []
        self._build(model)

    def _build(self, model: cobra.Model) -> None:
        flux = {
            row["id"]: row.get("cycle_flux", 0.0)
            for key in ("minimal_cycle", "minimal_cycle_if_enabled")
            for row in self.issue.evidence.get(key, [])
        }
        for e in self.issue.entities:
            if e.kind != "reaction" or e.id not in model.reactions:
                continue
            r = model.reactions.get_by_id(e.id)
            f = flux.get(r.id, 0.0)
            self.nodes[r.id] = ModelView.summarize(r) | {"label": r.id, "type": "reaction", "cycle_flux": f}
            for m, c in r.metabolites.items():
                self.nodes.setdefault(
                    m.id,
                    {
                        "id": m.id,
                        "label": m.id,
                        "type": "metabolite",
                        "name": m.name,
                        "compartment": m.compartment,
                        "currency": ModelView.base_id(m) in self.CURRENCY,
                    },
                )
                src, dst = (r.id, m.id) if (c > 0) == (f >= 0) else (m.id, r.id)
                self.edges.append({"id": f"{src}->{dst}", "source": src, "target": dst, "stoichiometry": abs(c)})

    def write(self, out_dir: str | Path, fmt: str = "cyjs") -> Path:
        if fmt not in self.FORMATS:
            raise ValueError(f"unknown format {fmt}; choose from {self.FORMATS}")
        out = Path(out_dir)
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"{self.issue.id.replace(':', '_')}.{fmt}"
        path.write_text(getattr(self, f"_{fmt}")())
        return path

    def _cyjs(self) -> str:
        return json.dumps(
            {
                "data": {"name": self.issue.id, "title": self.issue.title},
                "elements": {"nodes": [{"data": self._flat(n)} for n in self.nodes.values()], "edges": [{"data": e} for e in self.edges]},
            },
            indent=1,
        )

    def _sif(self) -> str:
        return "".join(
            f"{e['source']}\t{'produces' if self.nodes[e['source']]['type'] == 'reaction' else 'consumed_by'}\t{e['target']}\n"
            for e in self.edges
        )

    def _graphml(self) -> str:
        nodes = [self._flat(n) for n in self.nodes.values()]
        keys = sorted({k for n in nodes for k in n} - {"id"})
        lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">']
        lines += [f'  <key id="{k}" for="node" attr.name="{k}" attr.type="string"/>' for k in keys]
        lines += [
            '  <key id="stoichiometry" for="edge" attr.name="stoichiometry" attr.type="double"/>',
            f'  <graph id="{escape(self.issue.id)}" edgedefault="directed">',
        ]
        for n in nodes:
            lines.append(
                f'    <node id="{escape(n["id"])}">'
                + "".join(f'<data key="{k}">{escape(str(n[k]))}</data>' for k in keys if k in n)
                + "</node>"
            )
        for e in self.edges:
            lines.append(
                f'    <edge source="{escape(e["source"])}" target="{escape(e["target"])}"><data key="stoichiometry">{e["stoichiometry"]}</data></edge>'
            )
        return "\n".join(lines + ["  </graph>", "</graphml>"]) + "\n"

    @staticmethod
    def _flat(node: dict) -> dict:
        return {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in node.items()}
