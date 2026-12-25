---
name: memote
description: Run and interpret MEMOTE, the community test suite for genome-scale metabolic models (snapshot reports, individual support functions), including its known blind spots. Use when asked for a model quality score or a standard test report.
---

# MEMOTE

```bash
memote report snapshot --filename report.html model.xml   # full HTML report
memote run model.xml                                      # pytest-style run, results to the terminal
```

From Python, the support functions are reusable on their own:

| Question | Function |
|---|---|
| energy-generating cycles | `memote.support.consistency.detect_energy_generating_cycles(model, "MNXM3")` (ATP; see `ENERGY_COUPLES`) |
| blocked biomass precursors | `memote.support.biomass.find_blocked_biomass_precursors(biomass_rxn, model)` |
| ATP maintenance reaction | `memote.support.basic.find_ngam(model)` |
| annotation gaps | `memote.support.annotation.generate_component_annotation_overview(model.metabolites, "chebi")` |
| malformed ids | `memote.support.annotation.generate_component_annotation_miriam_match(elements, "metabolites", "chebi")` |

## Interpreting the score

The snapshot score weights test sections; a high score does not mean the model predicts well,
only that it passes formal tests. Read the failed tests, not the number.

## Blind spots we measured (memote 0.17.0, Dec 2026)

- **No tolerance in the EGC test**: a cycle is reported when the objective is `> 0.0`. After a
  prior optimisation GLPK warm-starts and can return ~1e-18, so the same model gets a 132-reaction
  "NADH cycle" or none depending on what ran before. Run the test on a fresh copy and apply a tolerance.
- **Bounds are relaxed before EGC tests** (`close_boundaries_sensibly`): reactions fixed to (0, 0)
  become (0, 1), and backward-only reactions (-1000, 0) become forward-only (0, 1). iJO1366 therefore
  "has" seven EGCs that all depend on the disabled reaction SPODM.
- `find_components_without_annotation` counts an SBO term as an annotation.
- Metabolites are found through MetaNetX annotations; models without them get errors on some tests
  (the L-glutamate test failed on a CarveMe draft: the metabolite could not be identified uniquely).
