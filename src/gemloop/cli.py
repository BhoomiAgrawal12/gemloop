"""Command-line entry point.

  gemloop assess MODEL [--cross-check memote,refinegems] [--media M9,LB] [--json]
  gemloop curate MODEL --reference iJO1366 --out curated/     # apply verified fixes automatically
  gemloop network MODEL ISSUE_ID --out nets/ [--fmt cyjs]      # Cytoscape export of one issue
"""

from __future__ import annotations

import argparse
import json
import warnings

from .assess import Assessor
from .bench.agents import ScriptedAgent
from .checks import CheckOptions
from .export import IssueNetwork
from .workspace import Workspace

warnings.filterwarnings("ignore")


class Cli:
    def __init__(self, args: argparse.Namespace):
        self.args = args
        options = CheckOptions(
            cross_check=tuple(x for x in args.cross_check.split(",") if x),
            media=tuple(x for x in args.media.split(",") if x),
            max_growth=args.max_growth,
            growth_objective=not args.no_growth_objective,
        )
        self.ws = Workspace(Assessor(options))
        self.model_id = self.ws.load(args.model).model_id
        for ref in args.reference:
            self.ws.load_reference(ref)

    def assess(self) -> None:
        report = self.ws.report(self.model_id)
        if self.args.json:
            print(report.model_dump_json(indent=2))
            return
        print(f"{self.model_id}: objective {report.objective}  {report.by_severity}")
        for c in report.checks:
            print(f"  check {c.name:15s} [{c.engine}] {c.status} {c.seconds:.1f}s {c.message or ''}")
        for i in report.issues:
            print(f"  {i.severity.name:8s} {i.id:34s} {i.title}")
        for key, value in report.extras.get("egc", {}).items():
            if key.endswith("_detected"):
                print(f"  cross-check {key.removesuffix('_detected')}: {value}")

    def curate(self) -> None:
        run = ScriptedAgent(max_edits=self.args.max_edits, model_id=self.model_id).run(self.ws, "", set(self.args.ignore))
        for step in run.steps:
            print(f"  {step['issue']}: {step['action']}")
        paths = self.ws.export(self.model_id, self.args.out)
        print(json.dumps(paths, indent=2))

    def network(self) -> None:
        issue = self.ws.report(self.model_id).issue(self.args.issue)
        if issue is None:
            raise SystemExit(f"no issue {self.args.issue!r}; run `gemloop assess` to list issues")
        print(IssueNetwork(self.ws.session(self.model_id).head.model, issue).write(self.args.out, self.args.fmt))


def main() -> None:
    ap = argparse.ArgumentParser(prog="gemloop", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["assess", "curate", "network"])
    ap.add_argument("model", help="SBML/JSON path or bundled model (textbook, iJO1366, salmonella)")
    ap.add_argument("issue", nargs="?", help="issue id (network command)")
    ap.add_argument("--reference", action="append", default=[], help="curated reference model (repeatable)")
    ap.add_argument("--cross-check", default="", help="comma-separated: memote,refinegems")
    ap.add_argument("--media", default="", help="comma-separated refineGEMs media for a growth profile")
    ap.add_argument("--max-growth", type=float, default=2.5)
    ap.add_argument("--no-growth-objective", action="store_true", help="model does not optimise growth")
    ap.add_argument("--ignore", action="append", default=[], help="issue id to leave alone during curate")
    ap.add_argument("--max-edits", type=int, default=8)
    ap.add_argument("--out", default="gemloop_out")
    ap.add_argument("--fmt", choices=IssueNetwork.FORMATS, default="cyjs")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    getattr(Cli(args), args.command)()


if __name__ == "__main__":
    main()
