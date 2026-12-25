---
name: growth-plausibility
description: Judge whether a metabolic model's growth predictions are biologically plausible and fix the common causes - growth without uptake, no growth (blocked biomass precursors, gap-filling), unrealistically fast growth (open media in drafts), and missing ATP maintenance. Use for GROWTH:* issues or before trusting any FBA growth number.
---

# Growth plausibility

Ask three questions, in this order.

## 1. Does it grow from nothing? (GROWTH:FREE_LUNCH, critical)

All exchanges and sinks closed, objective still > 0: something creates mass. Check EGCs
first (they often travel together), then mass-imbalanced reactions and demand reactions
that can run backwards.

## 2. Does it grow at all? (GROWTH:NONE)

`evidence.blocked_biomass_precursors` (memote) lists what cannot be made. Two remedies:
- open a missing nutrient (wrong medium) - check what the medium lacks before gap-filling;
- gap-fill from a curated reference (`propose_fixes` runs COBRApy's MILP gap-filler against
  the loaded reference and returns minimal reaction sets). Prefer the smallest set and check
  that the added reactions have gene evidence in your organism.

Media matter: refineGEMs' database M9 has no trace metals, so iJO1366 does not grow on it
(it needs Co2+, Mo, Ni2+ ...). The report lists "default-medium nutrients absent" for that reason.

## 3. Is the rate believable? (GROWTH:TOO_HIGH, GROWTH:ATPM_UNCONSTRAINED)

Fast-growing bacteria double in ~20 min (about 2 1/h). Above 2.5 1/h, look at
`top_uptakes`. A fresh CarveMe draft of E. coli MG1655 loaded with all 334 exchanges open
at 1000 mmol/gDW/h and "grew" at 66 1/h, taking up 2-oxoglutarate at ~900. Applying a
defined medium (the reference's, or a refineGEMs medium) is the right fix; capping single
uptakes one by one is not.

ATP maintenance (ATPM, non-growth-associated) must have a positive lower bound. E. coli
models use about 3.15 mmol/gDW/h (iJO1366); other organisms differ - take the value from
literature or a related curated model, and say where it came from in the rationale.

## Limits

Not every model optimises growth (tissue, community or production models). Disable the
check with `growth_objective=False` rather than "fixing" a model into growing.
