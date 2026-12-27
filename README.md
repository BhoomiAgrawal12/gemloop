# gemloop

Verified, structured quality feedback for LLM agents that curate genome-scale metabolic models.

A prototype for NRNB GSoC idea [#280](https://github.com/nrnb/GoogleSummerOfCode/issues/280)
(*Provide established Metabolic Systems Biology tooling for Reconstruction and Analysis with LLMs*),
built around the mentors' request of 2026-12-20: detect quality issues, and give feedback that is
*"sufficiently informative and structured"* for an LLM to propose a targeted correction and then
reassess the model. Priorities follow their ordering: energy-generating cycles, then growth
behaviour, then annotation.

```
assess ──► issue + evidence ──► verified fix candidates ──► apply ──► new revision ──► reassess
 (EGC > growth > annotation)      (each tried on a copy)      (refuses regressions)     (changelog + replay)
```

gemloop does not replace the community tools; it orchestrates them. memote and refineGEMs run as
cross-checks, media come from the refineGEMs database, COBRApy does every simulation, and the result
is served over MCP with SKILL.md files (also wired for OpenCode).

## What it does

- **Energy-generating cycles** with all 15 Fritzemeier et al. (2017) dissipation tests, the
  *minimal* reaction set of each cycle (pFBA), and a separate report of cycles that are masked only
  by reactions fixed to zero (what memote and refineGEMs report on iJO1366).
- **Growth plausibility**: growth with every uptake closed, no growth (with memote's blocked biomass
  precursors), implausibly fast growth (with the uptakes responsible), ATP maintenance, and growth
  on refineGEMs media.
- **Mass/charge balance** (charge-only imbalances of drafts reported separately) and **annotation**
  coverage and identifier format (memote).
- **Fix candidates** for each issue family - reversibility, reference bounds or stoichiometry,
  gap-filling from a curated reference, defined media, ATP maintenance, annotation transfer - each
  verified on a copy and ranked before the agent sees it.
- **Revisions**: every accepted change is verified, recorded with its rationale, and exported with a
  `replay.py` that reproduces the curated model from the original.
- **MCP server** with a 12-tool default surface (about 3.1k tokens of schema); analysis, media and
  Cytoscape-export tools appear per session via `enable_toolset` (20 tools, about 4.4k tokens).
- **Skills**: usage-focused SKILL.md files for the curation workflow, EGCs, growth, annotation, and
  for CarveMe, COBRApy, memote and refineGEMs, written from hands-on runs (including their pitfalls).
- **Benchmark** with ground truth: curated models with injected, verified defects; deterministic
  scoring; a scripted agent; and an LLM agent ablation (raw tools vs structured feedback vs feedback
  plus verified proposals).

## Quickstart

```bash
uv sync
uv run gemloop assess examples/carveme_mg1655/ecoli_mg1655_carveme_draft.xml.gz --reference iJO1366 --cross-check refinegems,memote
uv run gemloop curate examples/carveme_mg1655/ecoli_mg1655_carveme_draft.xml.gz --reference iJO1366 --out curated/
uv run gemloop network iJO1366 EGC-MASKED:ATP --out nets/        # open in Cytoscape
```

**MCP server** (stdio for local clients, HTTP for remote):

```bash
uv run gemloop-mcp --reference iJO1366                                 # stdio
uv run gemloop-mcp --transport http --port 8765 --reference iJO1366     # http://localhost:8765/mcp
```

**OpenCode**: `opencode.json` registers the server and `.opencode/skills` links the skills. Run
`opencode` in this directory (`opencode mcp list` shows `gemloop connected`). A tool-calling model
with a large context is needed for the full loop; the 4B local model used in the benchmark harness
did not finish OpenCode's much longer prompt within 25 minutes.

**Docker**: `docker compose up -d` serves MCP on port 8765 and mounts `./models` for your SBML files;
`docker compose --profile local-llm up -d` adds Ollama.

## Results

### CarveMe draft of *E. coli* MG1655 ([examples/carveme_mg1655](examples/carveme_mg1655/RESULTS.md))

CarveMe 1.6.6 with the free SCIP solver built a 2,474-reaction draft in about 10 minutes. Loaded in
COBRApy, all 334 exchanges were open and the draft "grew" at 66 1/h. gemloop flagged it, and two
verified edits (ATP maintenance from iJO1366, then iJO1366's medium) brought it to **0.94 1/h**,
against 0.98 1/h for the hand-curated iJO1366 of the same strain. No energy-generating cycles:
gemloop, memote and refineGEMs agree, although refineGEMs only "agrees" because it builds none of
its tests on CarveMe's `C_c`/`C_e` compartments.

### Benchmark ([docs/RESULTS.md](docs/RESULTS.md))

33 cases built from three curated models (e_coli_core, *Salmonella* iYS1720, iJO1366), each with
one injected defect of 7 kinds (reversed irreversible reaction, proton leak, removed essential
reaction, unlimited uptake, ATP maintenance switched off, stripped annotations, dropped water).

- **Checker, no agent**: detected 33/33, named the broken reaction 33/33, and the top-ranked
  verified fix repaired the model in 30/33.
- **Scripted agent** (applies the top verified proposal per issue): 30/33, no regressions.
- **LLM ablation**, qwen3:4b running locally, same 12 cases, one run each:

  | tools given to the model | success | runs that left a regression |
  |---|---|---|
  | raw (FBA, knockouts, search, unverified edits) | 1/12 | 3/12 |
  | + structured issues and verified edits | 1/12 | 0/12 |
  | + verified, ranked fix proposals | **8/12** | 0/12 |

  Feedback alone stopped the small model from breaking models and halved its prompt tokens; the
  verified proposals are what let it repair them. Small sample, one model - see the caveats in
  [docs/RESULTS.md](docs/RESULTS.md).

## Findings in the underlying tools

Reproducible with `uv run python scripts/upstream_checks.py --draft examples/carveme_mg1655/ecoli_mg1655_carveme_draft.xml.gz`;
details in [docs/upstream-notes.md](docs/upstream-notes.md).

- refineGEMs 2.0.0 builds the glutamate EGC test from D-glucose, runs DMMQL8 backwards, and only
  tries the first BiGG id of a substance (so `nh4` models never get the glutamate test).
- refineGEMs builds no EGC test on CarveMe drafts (`C_c`/`C_e` compartments) and returns `[]`.
- memote's EGC test has no tolerance: after one prior optimisation, GLPK returns 1e-18 and memote
  reports a 132-reaction NADH "cycle" on a model that has none.
- memote and refineGEMs re-enable reactions fixed to zero before testing; all seven EGCs they report
  in iJO1366 need the disabled SPODM.

## Layout

```
src/gemloop/
  model.py        ModelLoader, ModelView
  patches.py      typed patches (SetBounds, SetMedium, AddReactionFromReference, ...), PatchSet
  feedback.py     Issue, QualityReport, Verification, ProposedAction
  checks/         Check base + EGCCheck, GrowthCheck, BalanceCheck, AnnotationCheck; EGCDetector, GrowthAnalyzer, MediaLibrary
  assess.py       Assessor        verify.py   Verifier
  workspace.py    Workspace, Session, Revision, ReplayScript
  fixes.py        FixProposer subclasses, FixEngine
  server.py       GemloopServer (MCP)       cli.py   Cli        export.py   IssueNetwork (Cytoscape)
  bench/          DefectInjector subclasses, SuiteBuilder, Scorer, ScriptedAgent, LLMAgent, BenchmarkRunner
skills/           SKILL.md files served over MCP and to OpenCode
examples/         CarveMe walkthrough, OpenCode demo model
scripts/          upstream_checks.py
docs/             DESIGN.md, RESULTS.md, upstream-notes.md
```

## Limitations

- EGC tests cover the 15 Fritzemeier energy couples only.
- Fix candidates are verified to be *consistent*, not proven *correct*; directionality and
  stoichiometry should be confirmed with thermodynamics, literature or curated databases.
- Benchmark defects are injected into curated models; real curation errors are messier.
- Growth limits are generic; non-growth models need `--no-growth-objective`.

## AI use

Built with AI assistance (Claude). Every number in this README and in `docs/` was produced by
running the code in this repository; the commands to reproduce them are given next to each result.
