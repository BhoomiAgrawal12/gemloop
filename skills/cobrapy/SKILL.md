---
name: cobrapy
description: Load, simulate and edit constraint-based metabolic models with COBRApy (FBA, pFBA, FVA, knockouts, gap-filling, media) without corrupting the model, and interpret the numbers correctly. Use for any direct COBRApy work on SBML/JSON models.
---

# COBRApy essentials

```python
import cobra
model = cobra.io.read_sbml_model("model.xml")      # or cobra.io.load_model("textbook" | "iJO1366" | "salmonella")
solution = model.optimize()                         # FBA; solution.objective_value, solution.fluxes
growth = model.slim_optimize(error_value=float("nan"))  # fast, no fluxes; NaN means infeasible
```

## Edit safely

- Use the context manager for every exploratory change; it is undone on exit:
  `with model: model.reactions.PGI.knock_out(); print(model.slim_optimize())`
- Bounds, objective, added/removed reactions and medium changes are reverted; **annotation
  dictionaries are not** - copy the model if you will edit annotations.
- `model.copy()` copies the solver state too, including a warm-start basis.
  `cobra.io.from_json(cobra.io.to_json(model))` gives a clean solver.

## Common analyses

| Task | Call | Note |
|---|---|---|
| minimal total flux | `cobra.flux_analysis.pfba(model)` | good for "which reactions are needed" |
| flux ranges | `flux_variability_analysis(model, reaction_list, fraction_of_optimum=0.9)` | slow on big models: pass a list |
| knockouts | `single_reaction_deletion(model, ids)` | growth below ~1e-6 means essential |
| gap-filling | `cobra.flux_analysis.gapfill(model, universal, demand_reactions=False)` | MILP; returns lists of reactions from `universal` |
| medium | `model.medium = {"EX_glc__D_e": 10, ...}` | values are max **uptake**; unlisted exchanges are closed |

## Interpreting results

- Units are mmol/gDW/h for fluxes, 1/h for biomass. Growth > ~2.5 1/h is not biological; check the medium.
- `objective_value` near 1e-9 is zero. Always compare against a tolerance (gemloop uses 1e-6).
- FBA solutions are not unique; report pFBA or FVA ranges when individual fluxes matter.
- `reaction.check_mass_balance()` returns `{}` when balanced; boundary and biomass reactions are expected to be unbalanced.
