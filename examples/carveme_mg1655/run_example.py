"""End-to-end example: CarveMe draft of E. coli MG1655 -> assess -> verified curation -> compare.

    uv run python examples/carveme_mg1655/run_example.py

Writes RESULTS.md, the curated model with changelog/replay, and a Cytoscape network of the
ATP cycle that iJO1366's disabled SPODM reaction masks.
"""

from __future__ import annotations

import time
import warnings
from pathlib import Path

from gemloop.assess import Assessor
from gemloop.bench.agents import ScriptedAgent
from gemloop.checks import CheckOptions, EGCDetector
from gemloop.export import IssueNetwork
from gemloop.model import ModelView
from gemloop.workspace import Workspace

warnings.filterwarnings("ignore")
HERE = Path(__file__).resolve().parent


class DraftWalkthrough:
    def __init__(self, draft: Path, reference: str = "iJO1366"):
        options = CheckOptions(cross_check=("refinegems", "memote"), media=("M9", "LB"))
        self.ws = Workspace(Assessor(options), root=HERE / "out")
        self.model_id = self.ws.load(str(draft), "mg1655_draft").model_id
        self.reference = self.ws.load_reference(reference)
        self.lines: list[str] = []

    def add(self, *lines: str) -> None:
        self.lines += lines

    def assess(self) -> None:
        t0 = time.time()
        report = self.ws.report(self.model_id)
        m = self.ws.session(self.model_id).head.model
        egc = report.extras["egc"]
        self.add(
            "## 1. Draft assessment",
            "",
            f"{len(m.reactions)} reactions, {len(m.metabolites)} metabolites, {len(m.genes)} genes; "
            f"compartments {sorted(m.compartments)}. Assessment took {time.time() - t0:.0f} s.",
            "",
            "| severity | issue | title |",
            "|---|---|---|",
            *[f"| {i.severity.name} | `{i.id}` | {i.title} |" for i in report.issues],
            "",
            f"Energy-generating cycles: gemloop {sorted(i.id for i in report.issues if i.id.startswith('EGC'))}, "
            f"refineGEMs {egc.get('refinegems_detected')}, memote {egc.get('memote_detected')}. "
            "refineGEMs builds none of its 15 tests on this draft (compartments `C_c`/`C_e`), so its empty "
            "list is not evidence; see docs/upstream-notes.md.",
            "",
            f"Growth on refineGEMs media: {report.extras['growth'].get('growth_profile')}",
            "",
        )

    def curate(self) -> None:
        before = ModelView(self.ws.session(self.model_id).head.model).objective()
        run = ScriptedAgent(max_edits=6, model_id=self.model_id).run(self.ws, self.reference, set())
        after_model = self.ws.session(self.model_id).head.model
        self.add(
            "## 2. Verified curation (scripted agent, reference iJO1366)",
            "",
            "| step | issue | action | resolved |",
            "|---|---|---|---|",
            *[f"| {n} | `{s['issue']}` | {s['action']} | {', '.join(s.get('resolved', [])) or '-'} |" for n, s in enumerate(run.steps, 1)],
            "",
            f"Objective: {before:.2f} 1/h before, {ModelView(after_model).objective():.3f} 1/h after "
            f"({run.edits} applied edits). Remaining: {self.ws.report(self.model_id).by_severity}.",
            "",
        )
        paths = self.ws.export(self.model_id, HERE / "out" / "curated")
        self.add(f"Exported: {', '.join(Path(p).name for p in paths.values())} (in `out/curated/`).", "")

    def compare_with_reference(self) -> None:
        draft = self.ws.session(self.model_id).head.model
        ref = self.ws.references[self.reference]
        shared = {r.id for r in draft.reactions} & {r.id for r in ref.reactions}
        direction = [
            rid for rid in shared if (draft.reactions.get_by_id(rid).lower_bound < 0) != (ref.reactions.get_by_id(rid).lower_bound < 0)
        ]
        self.add(
            "## 3. Draft vs. the curated model of the same strain (iJO1366)",
            "",
            f"- Reactions: draft {len(draft.reactions)}, iJO1366 {len(ref.reactions)}, shared ids {len(shared)}.",
            f"- Shared reactions with a different reversibility: {len(direction)} (e.g. {', '.join(sorted(direction)[:8])}).",
            f"- iJO1366 objective on its own medium: {ModelView(ref).objective():.3f} 1/h; curated draft: {ModelView(draft).objective():.3f} 1/h.",
            "",
        )

    def masked_cycle_network(self) -> None:
        ref = self.ws.references[self.reference]
        report = Assessor(CheckOptions()).assess(ref, self.reference)
        issue = report.issue("EGC-MASKED:ATP")
        path = IssueNetwork(ref, issue).write(HERE / "networks", "cyjs")
        self.add(
            "## 4. A masked cycle in iJO1366, exported for Cytoscape",
            "",
            f"Under its published constraints iJO1366 has no EGC (gemloop: {sorted(EGCDetector(ref).positive_tests())}). "
            f"Re-enabling the disabled reactions gives {sorted(EGCDetector(ref).positive_tests('structural'))}; the ATP "
            f"cycle runs through {', '.join(r['id'] for r in issue.evidence['minimal_cycle_if_enabled'])} and is held back only by "
            f"{', '.join(issue.evidence['disabled_reactions_in_cycle'])}. Network: `networks/{path.name}`.",
            "",
        )

    def write(self) -> Path:
        out = HERE / "RESULTS.md"
        out.write_text("\n".join(["# CarveMe draft of E. coli MG1655: assessment and curation", "", *self.lines]))
        return out


if __name__ == "__main__":
    walk = DraftWalkthrough(HERE / "ecoli_mg1655_carveme_draft.xml.gz")
    for step in (walk.assess, walk.curate, walk.compare_with_reference, walk.masked_cycle_network):
        step()
    print(walk.write().read_text())
