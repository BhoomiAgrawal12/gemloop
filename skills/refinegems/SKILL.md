---
name: refinegems
description: Use refineGEMs (draeger-lab) to curate and analyse genome-scale models - media database, growth simulation, energy-generating cycle detection and resolution, annotation polishing - with notes on assumptions and current pitfalls. Use when working with refineGEMs or its media database.
---

# refineGEMs

Toolbox from the Dräger lab for curating and analysing GEMs: media database, growth analysis,
EGC detection and greedy resolution, gap-filling, annotation (MIRIAM, SBO), comparisons.
Docs: https://refinegems.readthedocs.io

## Media database

```python
from refinegems.classes.medium import load_medium_from_db
medium = load_medium_from_db("M9")                         # 15 media: M9, LB, BHI, RPMI, CGXII, ...
cobra_medium = medium.export_to_cobra(namespace="BiGG")    # {"EX_glc__D_e": 10.0, ...}
model.medium = {k: v for k, v in cobra_medium.items() if k in {r.id for r in model.exchanges}}
```

- Media lists every candidate id (e.g. both `EX_nh3_e` and `EX_nh4_e`); filter to exchanges the model has.
- The database M9 has no trace metals: iJO1366 does not grow on it (needs Co2+, Mo, Ni2+, ...).
  That is a medium definition question, not a model defect.

## Energy-generating cycles

```python
from refinegems.classes.egcs import EGCSolver, GreedyEGCSolver
found = EGCSolver().find_egcs(model)                       # names, e.g. ["ATP", "PROTON"]
values, reactions = EGCSolver().find_egcs(model, with_reacs=True)
GreedyEGCSolver().solve_egcs(model)                        # tries bound/reversibility edits
```

Assumptions: BiGG namespace, compartments named `c` and `e`, exchanges closed, internal bounds
scaled to [-1, 1] / [0, 1] by reversibility.

## Pitfalls in 2.0.0 (verified Dec 2026; reproduction in docs/upstream-notes.md)

1. The `GLU` dissipation reaction is built from **D-glucose** (`glc__D + h2o -> akg + nh3 + 2 h`)
   instead of L-glutamate, so glutamate EGCs are missed (an injected one was not detected).
2. `DMMQL8` runs backwards (`2dmmq8 -> 2dmmql8 + 2 h`). Q8H2 and MQL8 are correct only because the
   database rows "Ubiquinone-8"/"Menaquinone-8" carry the reduced-form ids.
3. `check_metab_integration` stops at the first BiGG id not in the model ("Ammonia" -> `nh3`, `nh4`),
   so BiGG models using `nh4` never get the glutamate test.
4. On CarveMe drafts (compartments `C_c`, `C_e`) no dissipation reaction is built and the result
   is an empty list, indistinguishable from "no EGC".
5. `limit_bounds` re-enables reactions fixed to (0, 0) and turns backward-only reactions forward,
   the same choice memote makes. Good for structural analysis; state it when reporting.
