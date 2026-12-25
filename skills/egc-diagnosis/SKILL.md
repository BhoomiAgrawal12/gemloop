---
name: egc-diagnosis
description: Detect, interpret and remove energy-generating cycles (EGCs) in genome-scale metabolic models - what the dissipation test does, how to read a minimal cycle, typical causes, choosing the least invasive fix, and pitfalls of memote/refineGEMs/CarveMe models. Use for any EGC:* or EGC-MASKED:* issue or when growth seems to come "for free".
---

# Energy-generating cycles

An EGC charges an energy metabolite (ATP, NADH, a proton gradient, ...) with no nutrient
uptake. Such a model is thermodynamically impossible and inflates growth and yield
predictions (Fritzemeier et al. 2017, doi:10.1371/journal.pcbi.1005494).

## How the test works

For each of 15 couples (ATP, CTP, GTP, UTP, ITP, NADH, NADPH, FADH2, FMNH2, Q8H2, MQL8,
DMMQL8, acetyl-CoA, L-glutamate, proton gradient) a dissipation reaction is added, e.g.
`atp + h2o -> adp + pi + h`. All exchange, demand and sink reactions are closed and internal
bounds are scaled to [-1, 1] (reversible) or [0, 1] / [-1, 0] (irreversible). If the
dissipation reaction can still carry flux (> 1e-6), the network regenerates that metabolite
from nothing. Parsimonious FBA then gives the *minimal* set of reactions in the cycle.

## Interpreting a result

- One root cause usually triggers several tests: a wrong ATP-coupled reaction shows up as
  EGC:ATP, EGC:CTP, EGC:GTP, ... (`shares_reactions_with`). Fix the shared reaction once.
- Typical causes, most to least common:
  1. a transporter or enzyme that is reversible but should not be (look for `reversible` cycle reactions);
  2. a proton-coupled transporter translocating too many protons (balanced, so mass-balance checks miss it);
  3. a mass-imbalanced reaction (`imbalance` non-empty) - correct the stoichiometry rather than the bounds;
  4. duplicate reactions that differ only in cofactor (NAD vs NADP).
- Prefer restricting a direction over deleting a reaction; deletion removes genuine capability.

## Constrained vs structural (EGC-MASKED)

`EGC:*` uses the model's real constraints. `EGC-MASKED:*` appears only when reactions the
curators fixed to (0, 0) are switched back on - which is exactly what memote's
`close_boundaries_sensibly` and refineGEMs' `limit_bounds` do. Example: in iJO1366 the
ATP/CTP/GTP/UTP/ITP/acetyl-CoA/proton cycles all require SPODM (bounds fixed to 0):
memote and refineGEMs report seven EGCs, gemloop reports none under the published
constraints plus seven masked ones that name SPODM as load-bearing. Both views are useful:
the knockout hides a structural cycle that returns if someone re-enables the reaction.

## Pitfalls we hit (Dec 2026)

- **memote noise**: memote calls any objective `> 0.0` a cycle. After one prior optimisation
  GLPK warm-starts and returns ~1e-18, and memote reports a 132-reaction "NADH cycle" on a
  model that has none. Use a tolerance (gemloop: 1e-6) or a fresh solver.
- **refineGEMs 2.0.0**: the GLU test is built from D-glucose instead of L-glutamate, DMMQL8
  runs backwards, and ammonia/ammonium is matched only on the first candidate id, so the
  glutamate test is silently skipped on BiGG models using `nh4`. Its tests also assume
  compartments `c`/`e`; on CarveMe drafts (`C_c`, `C_e`) it builds zero tests and returns
  "no EGC".
- **memote/refineGEMs bound scaling** maps a backward-only reaction (-1000, 0) to (0, 1),
  i.e. reverses it. gemloop keeps the allowed direction.
