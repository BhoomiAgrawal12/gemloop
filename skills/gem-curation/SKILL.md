---
name: gem-curation
description: Run a verified quality-curation loop on a genome-scale metabolic model (SBML/JSON) with the gemloop MCP tools - assess, read evidence, choose a verified fix, apply, re-assess, export with provenance. Use whenever an agent is asked to check, debug, repair or "clean up" a GEM, including fresh CarveMe drafts.
---

# GEM curation loop

The model is the source of truth; you are not. Every change goes through a tool that
verifies it on a copy first. Never claim a fix worked without the verification result.

## Loop

1. `load_model(source)` and, if a curated model of the same or a related organism exists,
   `load_reference("iJO1366")` (or another curated model). A reference turns guesses into evidence.
2. `assess_model(model_id)` - issues come sorted by severity:
   - **CRITICAL**: energy-generating cycles (EGC:*), growth with all uptakes closed. The model is physically implausible; fix these first.
   - **MAJOR**: no growth, implausible growth rate, ATP maintenance not enforced, EGCs masked only by disabled reactions.
   - **MODERATE**: mass/charge imbalance, annotation gaps, malformed identifiers.
3. For the first unresolved issue: `get_issue` for evidence, then `propose_fixes`.
4. Pick a candidate. Prefer, in this order:
   1. a fix backed by the reference model (same reaction, different bounds/stoichiometry);
   2. the smallest change (restrict a direction < reverse < block/remove);
   3. one that resolves several issues at once (check `shares_reactions_with` / `resolved`).
   Reject any candidate whose verification says `regresses` unless you can justify it biologically.
5. `apply_patches(..., rationale=...)` with a one-sentence *biological* rationale, not "tool said so".
6. Re-assess. Fixes interact: one corrected reversibility often removes 3-7 EGC issues together.
7. Stop when no CRITICAL/MAJOR issues remain or no candidate improves the model. Then `export_model`
   (curated SBML, `changelog.json`, `replay.py`, final report).

## Reading the evidence

- `minimal_cycle` lists the few reactions that sustain an EGC, with the direction they run in the cycle.
  A reversible transporter or a reaction with `imbalance` is the usual culprit.
- `growth_ratio` in a verification is new/old objective. A fix for *implausibly high* growth is supposed to lower it;
  any other fix that more than halves growth is treated as a regression.
- `confidence: low` (e.g. charge-only imbalance in drafts) means "probably missing data", not "wrong model".

## Assumptions and limits

- EGC tests cover the 15 energy couples of Fritzemeier et al. 2017 only.
- "Plausible growth" uses generic limits (no growth, > 2.5 1/h). Tissue or non-growth models need `growth_objective=False`.
- A verified fix is *consistent*, not *proven correct*: confirm directionality with thermodynamics (eQuilibrator), literature or a curated database before publishing a model.
- Pre-existing issues in curated models (e.g. iJO1366's masked EGCs) are real findings, but not every one needs a change. Record the decision either way.
