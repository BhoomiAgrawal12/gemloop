# Design

## The problem

NRNB idea [#280](https://github.com/nrnb/GoogleSummerOfCode/issues/280) asks for MCP servers and
SKILLS.md documentation so LLM agents can use CarveMe, COBRApy, MEMOTE, refineGEMs and Cytoscape.
The mentors' comment of 2026-12-20 sets the priorities for model quality: energy-generating cycles
first, then growth behaviour, then annotation - and adds that it would be "particularly valuable
not only to detect quality issues but also to provide sufficiently informative and structured
feedback that enables the LLM to propose targeted corrections and subsequently reassess the model."

gemloop is a prototype of exactly that loop. It wraps the existing tools rather than replacing
them: memote and refineGEMs run as cross-checks, the refineGEMs media database supplies media,
and COBRApy does every simulation.

## The loop

```
load model ──► assess (checks in priority order) ──► issue with evidence + entities
                     ▲                                        │
                     │                                        ▼
              new revision ◄── apply (verified) ◄── propose fixes (each pre-verified)
                     │
                     └──► export: curated SBML, changelog.json, replay.py, report
```

Every patch is applied to a copy first and the relevant checks re-run. A change is refused if it
introduces a CRITICAL/MAJOR issue, stops growth, or more than halves the objective (unless the
issue being fixed is implausibly high growth, or the agent forces it). The agent always sees the
verdict, the issues resolved and introduced, and the growth ratio.

## Classes

| Layer | Class | Responsibility |
|---|---|---|
| model | `ModelLoader` | read/write SBML (incl. `.xml.gz`), JSON, YAML, MAT, bundled models; fresh solver copies |
| | `ModelView` | the only place that interprets a model: compartments (incl. CarveMe `C_c`), id suffixes, boundary reactions, uptake orientation, objective |
| edits | `PatchBase` + 7 subclasses, `PatchSet` | typed edits that validate and apply themselves; the same classes replay a session |
| checks | `Check` (template: timing, skip handling), `EGCCheck`, `GrowthCheck`, `BalanceCheck`, `AnnotationCheck` | one finding type each; registered in `checks.REGISTRY` |
| | `EGCDetector`, `DissipationBuilder`, `CrossChecker`, `GrowthAnalyzer`, `MediaLibrary` | reusable analysis pieces, used by checks, fixes, benchmark and server |
| loop | `Assessor`, `Verifier`, `Workspace`/`Session`/`Revision`, `ReplayScript` | run checks, compare reports, keep revisions with lineage |
| fixes | `FixProposer` + 6 subclasses, `FixEngine` | candidates per issue family, shared reference-evidence helpers, verification and ranking |
| interfaces | `GemloopServer`, `PathGuard`, `Cli`, `IssueNetwork` | MCP server, CLI, Cytoscape export |
| benchmark | `DefectInjector` + 7 subclasses, `SuiteBuilder`, `Scorer`, `Agent` (`ScriptedAgent`, `LLMAgent`), `ChatBackend` (`OllamaBackend`, `OpenAIBackend`), `BenchmarkRunner`, `ReportWriter` | ground-truth evaluation |

## Decisions

**Constrained and structural EGC tests.** memote and refineGEMs relax every bound to its
reversibility before testing, which re-enables reactions a curator fixed to (0, 0). gemloop tests
the model as published (CRITICAL `EGC:*`) and separately reports cycles that exist only when those
reactions are re-enabled (MAJOR `EGC-MASKED:*`, naming the load-bearing reactions). A verified fix
that turns `EGC:X` into `EGC-MASKED:X` counts as progress.

**Minimal cycles.** After a positive dissipation test, parsimonious FBA returns the smallest flux
set that sustains the cycle - typically 1-8 reactions instead of the 100+ a plain FBA solution
touches. That is what makes the feedback actionable for a small model.

**Ranking fixes.** Candidates must resolve the target issue; then fewer new issues, more resolved
issues, lower edit cost (restrict a direction 1, reverse 1.5, stoichiometry from reference 2,
block 4), and only then closeness of growth. Growth is a poor guide for EGC fixes because the cycle
itself inflates it. Blocking a direction that the curated reference keeps open costs +3 - this is
what stops "make ATP synthase irreversible" from winning.

**Progressive disclosure.** The default MCP surface has 12 tools (12.4k characters of schema,
about 3.1k tokens). Analysis, media and visualisation tools appear only after `enable_toolset`, per
session; with all of them enabled the list is 20 tools and 17.4k characters (about 4.4k tokens).

**Tolerances and solver state.** Every "is there flux" decision uses 1e-6. Cross-checks with memote
run on a JSON round-trip copy, because a warm-started GLPK basis returns 1e-18 noise that memote's
`> 0.0` test reports as a cycle.

**What is not here yet.** CarveMe runs outside the server (it needs DIAMOND and a MILP solver; see
`examples/carveme_mg1655`). There is no Neo4j layer: other prototypes cover SBML-to-graph
ingestion, and gemloop's evidence format can feed one. Thermodynamic evidence (eQuilibrator ΔG'°)
would be the next ranking signal for directionality fixes.
