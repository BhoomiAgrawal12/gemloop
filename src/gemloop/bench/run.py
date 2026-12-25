"""Benchmark CLI.

python -m gemloop.bench.run build    --out bench_out
python -m gemloop.bench.run checker  --out bench_out      # detection, localisation, top-k fix success
python -m gemloop.bench.run scripted --out bench_out      # deterministic agent over the tools
python -m gemloop.bench.run llm      --out bench_out --condition full --model qwen3:4b
python -m gemloop.bench.run report   --out bench_out      # markdown tables
"""

from __future__ import annotations

import argparse
import json
import time
import warnings
from collections import Counter, defaultdict
from pathlib import Path

import cobra

from ..fixes import FixEngine
from ..model import ModelLoader
from ..workspace import Workspace
from .agents import MODEL_ID, Agent, LLMAgent, OllamaBackend, OpenAIBackend, ScriptedAgent
from .score import Scorer
from .suite import Case, ModelCache, SuiteBuilder

warnings.filterwarnings("ignore")


class BenchmarkRunner:
    def __init__(self, out_dir: str | Path):
        self.out = Path(out_dir)
        self.out.mkdir(parents=True, exist_ok=True)
        self.scorer = Scorer()

    def cases(self, select: str = "") -> list[Case]:
        cases = SuiteBuilder.load(self.out)
        keys = [k for k in select.split(",") if k]
        return [c for c in cases if not keys or any(k in c.case_id for k in keys)]

    @staticmethod
    def workspace(case: Case) -> tuple[Workspace, cobra.Model]:
        ws = Workspace(root="workspace")
        corrupted = ModelLoader.load(case.corrupted_path)
        ws.add(corrupted.copy(), MODEL_ID, source=case.corrupted_path)
        ws.references[case.reference] = ModelCache.get(case.reference)
        return ws, corrupted

    def _save(self, name: str, rows: list[dict]) -> None:
        (self.out / f"{name}.json").write_text(json.dumps(rows, indent=1))

    # ------------------------------------------------------------------ evaluations

    def checker(self, cases: list[Case]) -> list[dict]:
        """No agent: is the defect detected and localised, and does the top proposed fix succeed?"""
        rows = []
        for case in cases:
            t0 = time.time()
            ws, corrupted = self.workspace(case)
            rep = ws.report(MODEL_ID)
            target = Scorer.injected_issues(case, rep.ids)
            detected = bool(target & rep.ids) and any(i.startswith(case.defect.expected_issue_prefix) for i in rep.ids)
            primary = next((rep.issue(i) for i in sorted(target) if rep.issue(i)), None)
            entities = {e.id for e in primary.entities} if primary else set()
            localized = (
                detected if case.defect.kind in ("unlimited_uptake", "strip_annotations") else bool(set(case.defect.targets) & entities)
            )
            cands = FixEngine(ws).propose(MODEL_ID, primary, 3) if primary else []
            if case.defect.kind == "remove_essential":  # a deleted reaction cannot be an entity; was it proposed back?
                localized = any(getattr(p, "reaction_id", None) in case.defect.targets for c in cands for p in c.patches)
            first_success = next((k for k, c in enumerate(cands, 1) if self._fix_succeeds(case, corrupted, c)), None)
            row = {
                "case_id": case.case_id,
                "kind": case.defect.kind,
                "base": case.base,
                "detected": detected,
                "localized": localized,
                "n_candidates": len(cands),
                "top1_fix_success": first_success == 1,
                "top3_fix_success": first_success is not None,
                "seconds": round(time.time() - t0, 1),
            }
            rows.append(row)
            print(
                f"  {case.case_id:45s} detected={detected!s:5s} localized={localized!s:5s} top1={row['top1_fix_success']!s:5s} top3={row['top3_fix_success']!s:5s}"
            )
        self._save("checker", rows)
        return rows

    def _fix_succeeds(self, case: Case, corrupted: cobra.Model, candidate) -> bool:
        trial, _ = self.workspace(case)
        rev, _ = trial.apply(MODEL_ID, candidate.patches, candidate.rationale)
        return rev is not None and self.scorer.score(case, corrupted, trial.session(MODEL_ID).head.model, 1)["success"]

    def agent(self, cases: list[Case], agent: Agent, tag: str, transcripts: bool = False) -> list[dict]:
        path = self.out / f"{tag}.json"
        rows = json.loads(path.read_text()) if path.exists() else []
        done = {r["case_id"] for r in rows}
        for case in cases:
            if case.case_id in done:
                continue
            ws, corrupted = self.workspace(case)
            if isinstance(agent, LLMAgent) and transcripts:
                agent.transcript = self.out / "transcripts" / tag / f"{case.case_id}.json"
            run = agent.run(ws, case.reference, set(case.base_issues))
            row = self.scorer.score(case, corrupted, ws.session(MODEL_ID).head.model, run.edits)
            row |= {
                "agent": agent.name,
                "turns": run.turns,
                "tool_calls": run.tool_calls,
                "tool_errors": run.tool_errors,
                "prompt_tokens": run.prompt_tokens,
                "completion_tokens": run.completion_tokens,
                "finished": run.finished,
                "seconds": round(run.seconds, 1),
                "steps": run.steps,
            }
            rows.append(row)
            self._save(tag, rows)
            print(
                f"  [{tag}] {case.case_id:45s} success={row['success']!s:5s} edits={run.edits} turns={run.turns} errors={run.tool_errors} {run.seconds:.0f}s"
            )
        return rows


class ReportWriter:
    def __init__(self, out_dir: str | Path):
        self.out = Path(out_dir)

    @staticmethod
    def rate(rows: list[dict], key: str) -> str:
        vals = [r[key] for r in rows if r.get(key) is not None]
        return f"{sum(bool(v) for v in vals)}/{len(vals)}" if vals else "-"

    @staticmethod
    def by_kind(rows: list[dict]) -> dict[str, list[dict]]:
        g = defaultdict(list)
        for r in rows:
            g[r["kind"]].append(r)
        return dict(sorted(g.items()))

    def _table(self, title: str, rows: list[dict], cols: list[tuple[str, str]]) -> list[str]:
        lines = [f"## {title}", "", "| defect | cases | " + " | ".join(h for h, _ in cols) + " |", "|---|---|" + "---|" * len(cols)]
        for kind, rs in list(self.by_kind(rows).items()) + [("**all**", rows)]:
            lines.append(f"| {kind} | {len(rs)} | " + " | ".join(fn(rs) for _, fn in cols) + " |")
        return lines + [""]

    def render(self) -> str:
        cases = SuiteBuilder.load(self.out)
        kinds = Counter(c.defect.kind for c in cases)
        lines = ["# Benchmark results", "", f"{len(cases)} cases: " + ", ".join(f"{k} ({v})" for k, v in sorted(kinds.items())), ""]
        chk = self.out / "checker.json"
        if chk.exists():
            lines += self._table(
                "Checker (no agent)",
                json.loads(chk.read_text()),
                [
                    ("detected", lambda rs: self.rate(rs, "detected")),
                    ("localized", lambda rs: self.rate(rs, "localized")),
                    ("top-1 fix", lambda rs: self.rate(rs, "top1_fix_success")),
                    ("top-3 fix", lambda rs: self.rate(rs, "top3_fix_success")),
                ],
            )
        for p in sorted(self.out.glob("agent_*.json")):
            rows = json.loads(p.read_text())
            lines += self._table(
                p.stem.removeprefix("agent_"),
                rows,
                [
                    ("success", lambda rs: self.rate(rs, "success")),
                    ("resolved", lambda rs: self.rate(rs, "resolved")),
                    ("no regression", lambda rs: f"{sum(not r['regressions'] for r in rs)}/{len(rs)}"),
                    ("growth ok", lambda rs: self.rate(rs, "growth_ok")),
                    ("exact restore", lambda rs: self.rate(rs, "exact_restore")),
                    ("mean edits", lambda rs: f"{sum(r['edits'] for r in rs) / len(rs):.1f}"),
                ],
            )
            if rows and rows[0].get("turns"):
                n = len(rows)
                lines += [
                    f"Mean per run: {sum(r['turns'] for r in rows) / n:.1f} turns, {sum(r['tool_calls'] for r in rows) / n:.1f} tool calls, "
                    f"{sum(r['tool_errors'] for r in rows) / n:.1f} tool errors, {sum(r['prompt_tokens'] for r in rows) / n:,.0f} prompt tokens, "
                    f"{sum(r['seconds'] for r in rows) / n:.0f} s; finished {sum(r['finished'] for r in rows)}/{n}.",
                    "",
                ]
        text = "\n".join(lines)
        (self.out / "RESULTS.md").write_text(text)
        return text


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["build", "checker", "scripted", "llm", "report"])
    ap.add_argument("--out", default="bench_out")
    ap.add_argument("--bases", default="textbook,salmonella,iJO1366")
    ap.add_argument("--cases", default="", help="comma-separated case ids or substrings")
    ap.add_argument("--condition", choices=list(LLMAgent.CONDITIONS), default="full")
    ap.add_argument("--model", default="qwen3:4b")
    ap.add_argument("--backend", choices=["ollama", "openai"], default="ollama")
    ap.add_argument("--base-url", default="http://localhost:11434")
    ap.add_argument("--max-turns", type=int, default=24)
    args = ap.parse_args()
    if args.command == "build":
        SuiteBuilder(args.out, tuple(args.bases.split(","))).build()
        return
    if args.command == "report":
        print(ReportWriter(args.out).render())
        return
    runner = BenchmarkRunner(args.out)
    cases = runner.cases(args.cases)
    if args.command == "checker":
        runner.checker(cases)
    elif args.command == "scripted":
        runner.agent(cases, ScriptedAgent(), "agent_scripted")
    else:
        backend = OllamaBackend(args.model, args.base_url) if args.backend == "ollama" else OpenAIBackend(args.model, args.base_url)
        tag = f"agent_llm_{args.model.replace(':', '-').replace('/', '-')}_{args.condition}"
        runner.agent(cases, LLMAgent(backend, args.condition, args.max_turns), tag, transcripts=True)


if __name__ == "__main__":
    main()
