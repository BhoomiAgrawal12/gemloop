"""Versioned model workspace: every accepted change is a new revision with its patches,
rationale and verification, so a curation session can be audited and replayed."""

from __future__ import annotations

import json
import pprint
import time
from dataclasses import dataclass, field
from pathlib import Path

import cobra

from .assess import Assessor
from .feedback import QualityReport, Verification
from .model import ModelLoader, ModelView
from .patches import PatchError, PatchSet
from .verify import Verifier


@dataclass
class LineageStep:
    revision: int
    rationale: str
    patches: list[dict]
    verdict: str
    resolved: list[str]


@dataclass
class Revision:
    number: int
    model: cobra.Model
    patches: list = field(default_factory=list)
    rationale: str = ""
    parent: int | None = None
    log: list[str] = field(default_factory=list)
    verification: Verification | None = None
    created: float = field(default_factory=time.time)
    lineage: list[LineageStep] = field(default_factory=list)  # steps that reproduce this model from revision 0
    report: QualityReport | None = None
    fast_reports: dict[tuple, QualityReport] = field(default_factory=dict)


@dataclass
class Session:
    model_id: str
    source: str
    revisions: list[Revision]

    @property
    def head(self) -> Revision:
        return self.revisions[-1]

    def revision(self, number: int) -> Revision:
        found = next((r for r in self.revisions if r.number == number), None)
        if found is None:
            raise KeyError(f"no revision {number}")
        return found


class Workspace:
    def __init__(self, assessor: Assessor | None = None, verifier: Verifier | None = None, root: str | Path = "workspace"):
        self.assessor = assessor or Assessor()
        self.verifier = verifier or Verifier()
        self.root = Path(root)
        self.sessions: dict[str, Session] = {}
        self.references: dict[str, cobra.Model] = {}

    # ------------------------------------------------------------------ loading

    def load(self, source: str, model_id: str | None = None) -> Session:
        model = ModelLoader.load(source)
        return self.add(model, model_id or model.id or Path(source).stem, source)

    def add(self, model: cobra.Model, model_id: str, source: str = "in-memory") -> Session:
        base, n = model_id, 2
        while model_id in self.sessions:
            model_id, n = f"{base}_{n}", n + 1
        s = Session(model_id=model_id, source=source, revisions=[Revision(0, model)])
        self.sessions[model_id] = s
        return s

    def load_reference(self, source: str, name: str | None = None) -> str:
        model = ModelLoader.load(source)
        name = name or model.id or Path(source).stem
        self.references[name] = model
        return name

    def session(self, model_id: str) -> Session:
        if model_id not in self.sessions:
            raise KeyError(f"unknown model_id {model_id!r}; loaded: {sorted(self.sessions)}")
        return self.sessions[model_id]

    # ------------------------------------------------------------------ reports

    def report(self, model_id: str) -> QualityReport:
        rev = self.session(model_id).head
        if rev.report is None:
            rev.report = self.assessor.assess(rev.model, model_id, rev.number)
        return rev.report

    def fast_report(self, model_id: str, verify_with: list[str] | None = None) -> QualityReport:
        rev = self.session(model_id).head
        fast = self.assessor.for_verification(verify_with)
        if fast.checks not in rev.fast_reports:
            rev.fast_reports[fast.checks] = fast.assess(rev.model, model_id, rev.number)
        return rev.fast_reports[fast.checks]

    # ------------------------------------------------------------------ verify / apply

    def _candidate(self, model_id: str, patches: list) -> tuple[cobra.Model, list, list[str]]:
        parsed = PatchSet.parse(patches)
        model = self.session(model_id).head.model.copy()
        log = PatchSet.apply(model, parsed, self.references)
        return model, parsed, log

    def verify(self, model_id: str, patches: list, verify_with: list[str] | None = None) -> Verification:
        try:
            candidate, _, log = self._candidate(model_id, patches)
        except (PatchError, ValueError) as exc:
            return Verification(verdict="invalid", notes=[str(exc)[:500]])
        before = self.fast_report(model_id, verify_with)
        after = self.assessor.for_verification(verify_with).assess(candidate, model_id, before.revision + 1)
        return self.verifier.compare(before, after, log)

    def apply(
        self, model_id: str, patches: list, rationale: str, force: bool = False, verify_with: list[str] | None = None
    ) -> tuple[Revision | None, Verification]:
        ver = self.verify(model_id, patches, verify_with)
        if ver.verdict == "invalid" or (ver.verdict == "regresses" and not force):
            return None, ver
        s = self.session(model_id)
        model, parsed, log = self._candidate(model_id, patches)
        rev = Revision(len(s.revisions), model, parsed, rationale, s.head.number, log, ver)
        rev.lineage = s.head.lineage + [LineageStep(rev.number, rationale, PatchSet.dump(parsed), ver.verdict, ver.resolved)]
        s.revisions.append(rev)
        return rev, ver

    def revert(self, model_id: str, to_revision: int, rationale: str = "revert") -> Revision:
        s = self.session(model_id)
        target = s.revision(to_revision)
        rev = Revision(
            len(s.revisions), target.model.copy(), [], f"{rationale} (to r{to_revision})", s.head.number, [f"reverted to r{to_revision}"]
        )
        rev.lineage = list(target.lineage)
        s.revisions.append(rev)
        return rev

    # ------------------------------------------------------------------ provenance

    def history(self, model_id: str) -> list[dict]:
        return [
            {
                "revision": r.number,
                "parent": r.parent,
                "rationale": r.rationale,
                "patches": [p.describe() for p in r.patches],
                "verdict": r.verification.verdict if r.verification else None,
                "resolved": r.verification.resolved if r.verification else [],
                "objective": round(ModelView(r.model).objective() or 0.0, 6),
            }
            for r in self.session(model_id).revisions
        ]

    def export(self, model_id: str, out_dir: str | Path | None = None, fmt: str = "sbml") -> dict[str, str]:
        s = self.session(model_id)
        out = Path(out_dir or self.root / model_id)
        out.mkdir(parents=True, exist_ok=True)
        model_path = ModelLoader.save(s.head.model, out / f"{model_id}_r{s.head.number}{'.json' if fmt == 'json' else '.xml'}")
        ModelLoader.save(s.revisions[0].model, out / "original.xml")
        (out / "changelog.json").write_text(
            json.dumps({"model_id": model_id, "source": s.source, "history": self.history(model_id)}, indent=2)
        )
        (out / "replay.py").write_text(ReplayScript(s).render())
        (out / "final_report.json").write_text(self.report(model_id).model_dump_json(indent=2))
        return {
            "model": str(model_path),
            "changelog": str(out / "changelog.json"),
            "replay": str(out / "replay.py"),
            "report": str(out / "final_report.json"),
        }


class ReplayScript:
    """Python script that re-applies the head revision's lineage to the saved original model."""

    TEMPLATE = '''"""Replay of a gemloop curation session ({n} steps). Generated; edit freely.
Source model: {source}
"""
from pathlib import Path

from gemloop.model import ModelLoader
from gemloop.patches import PatchSet

references = {{}}  # name -> cobra.Model; load the reference models this session used, if any
model = ModelLoader.load(str(Path(__file__).with_name("original.xml")))

STEPS = {steps}

for step in STEPS:
    PatchSet.apply(model, step["patches"], references)
    print(f"r{{step['revision']}}: {{step['rationale']}}")

print("objective after replay:", model.slim_optimize())
'''

    def __init__(self, session: Session):
        self.session = session

    def render(self) -> str:
        steps = [step.__dict__ for step in self.session.head.lineage]
        return self.TEMPLATE.format(n=len(steps), source=self.session.source, steps=pprint.pformat(steps, indent=1, width=110))
