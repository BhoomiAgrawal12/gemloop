"""gemloop MCP server.

Default surface: a small curation loop (assess -> get_issue -> propose_fixes ->
verify/apply -> reassess). Lower-level analysis, media and visualisation tools are
hidden until an agent calls enable_toolset, which keeps the tool list short for small
models (the "context bloat" problem named in NRNB idea #280).
"""

from __future__ import annotations

import json
import os
import warnings
from pathlib import Path
from typing import Annotated, Literal

from fastmcp import Context, FastMCP
from pydantic import Field

from .assess import LIMITATIONS
from .checks.growth import GrowthAnalyzer
from .checks.media import MediaLibrary
from .export import IssueNetwork
from .fixes import FixEngine
from .model import ModelLoader, ModelView
from .patches import Patch
from .workspace import Workspace

warnings.filterwarnings("ignore")

RO = {"readOnlyHint": True}
INSTRUCTIONS = """Curate genome-scale metabolic models with verified, structured feedback.
Loop: load_model -> assess_model -> get_issue -> propose_fixes -> apply_patches -> assess_model.
Fix issues in severity order (CRITICAL energy-generating cycles first, then growth, then annotation).
Every patch is verified on a copy before it is applied; regressions are refused unless forced.
Read the gem-curation skill resources for how to interpret results."""


class PathGuard:
    """Only bundled models and files under the working directory or $GEMLOOP_DATA may be read or written."""

    def __init__(self, extra: str | None = None):
        roots = [Path.cwd()] + [Path(p) for p in (extra or os.environ.get("GEMLOOP_DATA", "")).split(os.pathsep) if p]
        self.roots = [r.resolve() for r in roots]

    def check(self, source: str) -> str:
        if source in ModelLoader.BUNDLED:
            return source
        p = Path(source).expanduser().resolve()
        if not any(p == r or r in p.parents for r in self.roots):
            raise ValueError(f"{source!r} is outside the allowed directories {[str(r) for r in self.roots]} (set GEMLOOP_DATA)")
        return str(p)


class GemloopServer:
    TOOLSETS = {
        "analysis": "run_fba, run_fva, knockout, get_reaction, search_model",
        "media": "list_media, growth_on_media (refineGEMs media database)",
        "visualization": "export_issue_network (Cytoscape .cyjs / GraphML / SIF)",
    }

    def __init__(self, workspace: Workspace | None = None, skills_dir: str | Path | None = None, guard: PathGuard | None = None):
        self.ws = workspace or Workspace(root=os.environ.get("GEMLOOP_WORKSPACE", "workspace"))
        self.fixes = FixEngine(self.ws)
        self.guard = guard or PathGuard()
        default_skills = Path(__file__).resolve().parents[2] / "skills"
        self.skills_dir = Path(skills_dir or os.environ.get("GEMLOOP_SKILLS", default_skills))
        self.mcp = FastMCP("gemloop", instructions=INSTRUCTIONS)
        self._core_tools()
        self._optional_tools()
        self.mcp.disable(tags=set(self.TOOLSETS))
        self._resources()

    # ------------------------------------------------------------------ helpers

    def issue(self, model_id: str, issue_id: str):
        report = self.ws.report(model_id)
        found = report.issue(issue_id)
        if found is None:
            raise ValueError(f"no issue {issue_id!r}; current issues: {sorted(report.ids)}")
        return found

    def head(self, model_id: str):
        return self.ws.session(model_id).head.model

    @staticmethod
    def trim(obj, max_list: int = 25):
        if isinstance(obj, dict):
            return {k: GemloopServer.trim(v, max_list) for k, v in obj.items()}
        if isinstance(obj, list):
            out = [GemloopServer.trim(v, max_list) for v in obj[:max_list]]
            return out + ([f"... {len(obj) - max_list} more"] if len(obj) > max_list else [])
        return obj

    # ------------------------------------------------------------------ core loop

    def _core_tools(self) -> None:
        mcp, ws = self.mcp, self.ws

        @mcp.tool(annotations=RO)
        def load_model(
            source: Annotated[str, Field(description="Path to SBML/JSON, or a bundled model: textbook, iJO1366, salmonella")],
            model_id: Annotated[str | None, Field(description="Handle to use in later calls")] = None,
        ) -> dict:
            """Load a model into the workspace and return its handle and size."""
            s = ws.load(self.guard.check(source), model_id)
            m = s.head.model
            return {
                "model_id": s.model_id,
                "reactions": len(m.reactions),
                "metabolites": len(m.metabolites),
                "genes": len(m.genes),
                "compartments": m.compartments,
                "objective": ModelView(m).objective(),
            }

        @mcp.tool(annotations=RO)
        def load_reference(
            source: Annotated[str, Field(description="Curated model used as evidence for fixes, e.g. 'iJO1366'")], name: str | None = None
        ) -> dict:
            """Load a curated reference model. propose_fixes uses it for bounds, stoichiometry, gap-filling and annotations."""
            return {"reference": ws.load_reference(self.guard.check(source), name), "available": sorted(ws.references)}

        @mcp.tool(annotations=RO)
        def assess_model(model_id: str, max_issues: Annotated[int, Field(ge=1, le=100)] = 15) -> dict:
            """Run all quality checks on the current revision. Returns issues sorted by severity (compact)."""
            return ws.report(model_id).compact(max_issues)

        @mcp.tool(annotations=RO)
        def get_issue(model_id: str, issue_id: str) -> dict:
            """Full evidence for one issue: involved reactions with equations, bounds, imbalance, cycle fluxes."""
            return self.trim(self.issue(model_id, issue_id).model_dump(mode="json", exclude={"suggested_actions"}))

        @mcp.tool(annotations=RO)
        def propose_fixes(
            model_id: str, issue_id: str, max_candidates: Annotated[int, Field(ge=1, le=10)] = 3, reference: str | None = None
        ) -> dict:
            """Candidate patches for an issue, each already verified on a copy of the model and ranked
            (target resolved, no new issues, growth preserved, smallest edit)."""
            cands = self.fixes.propose(model_id, self.issue(model_id, issue_id), max_candidates, reference)
            return {
                "issue_id": issue_id,
                "candidates": [
                    {
                        "rank": n + 1,
                        "patches": [p.model_dump() for p in c.patches[:50]],
                        "n_patches": len(c.patches),
                        "summary": [p.describe() for p in c.patches[:5]],
                        "rationale": c.rationale,
                        "cost": c.cost,
                        "verification": c.verification.model_dump(exclude={"notes"}) if c.verification else None,
                    }
                    for n, c in enumerate(cands)
                ],
                "note": "Candidates are verified, not proven biologically correct. Prefer rank 1 unless evidence says otherwise."
                if cands
                else "No automatic candidates; inspect get_issue evidence, load_reference, or enable_toolset('analysis').",
            }

        @mcp.tool(annotations=RO)
        def verify_patches(model_id: str, patches: list[Patch]) -> dict:
            """Dry-run patches on a copy: which issues they resolve or introduce and how growth changes."""
            return ws.verify(model_id, patches).model_dump()

        @mcp.tool
        def apply_patches(
            model_id: str,
            patches: list[Patch],
            rationale: Annotated[str, Field(description="Why this change is biologically justified")],
            force: Annotated[bool, Field(description="Apply even if verification reports a regression")] = False,
        ) -> dict:
            """Verify and apply patches, creating a new revision. Refuses invalid patches and regressions unless forced."""
            rev, ver = ws.apply(model_id, patches, rationale, force=force)
            out = {"applied": rev is not None, "verification": ver.model_dump()}
            if rev is not None:
                out |= {"revision": rev.number, "remaining": ws.report(model_id).by_severity}
            return out

        @mcp.tool(annotations=RO)
        def model_history(model_id: str) -> list[dict]:
            """All revisions with patches, rationale, verification verdict and objective."""
            return ws.history(model_id)

        @mcp.tool
        def revert(model_id: str, to_revision: int) -> dict:
            """Create a new revision identical to an earlier one."""
            rev = ws.revert(model_id, to_revision)
            return {"revision": rev.number, "objective": ModelView(rev.model).objective()}

        @mcp.tool
        def export_model(model_id: str, out_dir: str | None = None, fmt: Literal["sbml", "json"] = "sbml") -> dict:
            """Write the curated model, changelog.json, a replay.py script and the final report."""
            return ws.export(model_id, self.guard.check(out_dir) if out_dir else None, fmt)

        @mcp.tool(annotations=RO)
        def list_toolsets() -> dict:
            """Optional toolsets that can be enabled for this session."""
            return self.TOOLSETS

        @mcp.tool
        async def enable_toolset(name: Literal["analysis", "media", "visualization"], ctx: Context) -> dict:
            """Reveal an optional toolset for this session (keeps the default tool list short)."""
            await ctx.enable_components(tags={name})
            return {"enabled": name, "tools": self.TOOLSETS[name]}

    # ------------------------------------------------------------------ optional toolsets

    def _optional_tools(self) -> None:
        mcp = self.mcp

        @mcp.tool(tags={"analysis"}, annotations=RO)
        def run_fba(model_id: str, top: int = 15) -> dict:
            """Flux balance analysis on the current revision: objective and largest absolute fluxes."""
            sol = self.head(model_id).optimize()
            top_ids = sol.fluxes.abs().sort_values(ascending=False).head(top).index
            return {
                "status": sol.status,
                "objective": sol.objective_value,
                "top_fluxes": {k: round(float(sol.fluxes[k]), 4) for k in top_ids},
            }

        @mcp.tool(tags={"analysis"}, annotations=RO)
        def run_fva(model_id: str, reaction_ids: list[str], fraction_of_optimum: float = 0.9) -> dict:
            """Flux variability for selected reactions."""
            from cobra.flux_analysis import flux_variability_analysis

            df = flux_variability_analysis(self.head(model_id), reaction_list=reaction_ids, fraction_of_optimum=fraction_of_optimum)
            return json.loads(df.round(4).to_json(orient="index"))

        @mcp.tool(tags={"analysis"}, annotations=RO)
        def knockout(model_id: str, reaction_ids: list[str]) -> dict:
            """Objective after knocking out the given reactions together."""
            m = self.head(model_id)
            view = ModelView(m)
            base = view.objective()
            with m:
                for rid in reaction_ids:
                    m.reactions.get_by_id(rid).knock_out()
                after = view.objective()
            return {"objective_before": base, "objective_after": after}

        @mcp.tool(tags={"analysis"}, annotations=RO)
        def get_reaction(model_id: str, reaction_id: str) -> dict:
            """Equation, bounds, GPR, imbalance and annotations of one reaction."""
            r = self.head(model_id).reactions.get_by_id(reaction_id)
            return ModelView.summarize(r) | {"annotation": r.annotation}

        @mcp.tool(tags={"analysis"}, annotations=RO)
        def search_model(model_id: str, query: str, limit: int = 20) -> dict:
            """Find reactions and metabolites whose id or name contains the query (case-insensitive)."""
            m, q = self.head(model_id), query.lower()
            hit = lambda x: q in x.id.lower() or q in (x.name or "").lower()  # noqa: E731
            return {
                "reactions": [f"{r.id}: {r.name}" for r in m.reactions if hit(r)][:limit],
                "metabolites": [f"{x.id}: {x.name}" for x in m.metabolites if hit(x)][:limit],
            }

        @mcp.tool(tags={"media"}, annotations=RO)
        def list_media() -> list[str]:
            """Media available in the refineGEMs media database."""
            return MediaLibrary.names()

        @mcp.tool(tags={"media"}, annotations=RO)
        def growth_on_media(model_id: str, media: list[str]) -> dict:
            """Predicted growth on refineGEMs media, aerobic and anaerobic."""
            return GrowthAnalyzer(self.head(model_id)).profile(tuple(media))

        @mcp.tool(tags={"visualization"})
        def export_issue_network(
            model_id: str, issue_id: str, fmt: Literal["cyjs", "graphml", "sif"] = "cyjs", out_dir: str | None = None
        ) -> dict:
            """Write the reactions of an issue (e.g. an energy-generating cycle) as a network for Cytoscape."""
            target = Path(self.guard.check(out_dir)) if out_dir else self.ws.root / model_id
            path = IssueNetwork(self.head(model_id), self.issue(model_id, issue_id)).write(target, fmt)
            return {"path": str(path), "open_with": "Cytoscape: File > Import > Network from File"}

    # ------------------------------------------------------------------ skills, resources, prompts

    def _resources(self) -> None:
        mcp = self.mcp
        if self.skills_dir.is_dir():
            from fastmcp.server.providers.skills import SkillsDirectoryProvider

            mcp.add_provider(SkillsDirectoryProvider(roots=self.skills_dir))

        @mcp.resource("gemloop://checks", mime_type="text/markdown")
        def checks_doc() -> str:
            """What each check tests, its severity and known limitations."""
            return "\n".join(
                [
                    "# gemloop checks",
                    "- **egc** (CRITICAL): 15 Fritzemeier et al. 2017 dissipation tests with boundaries closed; minimal cycle via pFBA.",
                    "- **egc structural** (MAJOR): cycles that appear only if reactions fixed to (0,0) are re-enabled (memote/refineGEMs behaviour).",
                    "- **growth** (CRITICAL/MAJOR): growth with all uptakes closed; no growth; implausibly fast growth; ATP maintenance.",
                    "- **consistency** (MODERATE, MAJOR inside a cycle): mass and charge balance of internal reactions.",
                    "- **annotation** (MODERATE): MIRIAM cross-reference coverage and identifier format (memote).",
                    "",
                    "## Limitations",
                    *[f"- {x}" for x in LIMITATIONS],
                ]
            )

        @mcp.prompt
        def curate(model_source: str, reference: str = "iJO1366") -> str:
            """Standard curation session for one model."""
            return (
                f"Load {model_source} with load_model and {reference} with load_reference. Call assess_model. "
                "For each CRITICAL issue, then each MAJOR issue: call get_issue, then propose_fixes, and apply the "
                "best verified candidate with a one-sentence biological rationale. Re-assess after each change. "
                "Stop when no CRITICAL or MAJOR issues remain or no candidate improves the model. "
                "Finish with export_model and a short summary of what changed and why."
            )


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser(description="gemloop MCP server")
    ap.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--reference", action="append", default=[], help="preload a reference model (repeatable)")
    args = ap.parse_args()
    server = GemloopServer()
    for ref in args.reference:
        server.ws.load_reference(ref)
    if args.transport == "http":
        server.mcp.run(transport="http", host=args.host, port=args.port)
    else:
        server.mcp.run()


if __name__ == "__main__":
    main()
