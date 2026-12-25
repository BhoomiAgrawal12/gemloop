# Upstream notes

Problems found in the tools #280 builds on while developing gemloop. Every item reproduces
with `uv run python scripts/upstream_checks.py --draft examples/carveme_mg1655/ecoli_mg1655_carveme_draft.xml.gz`
(refineGEMs 2.0.0, memote 0.17.0, COBRApy 0.32.1, GLPK, December 2026). gemloop works around
each one; the right fix belongs upstream.

## refineGEMs: energy-generating cycle tests

`refinegems/classes/egcs.py` defines 15 dissipation reactions after Fritzemeier et al. (2017),
the same set as memote's `ENERGY_COUPLES`. Unchanged on `main` and on the 2.1.0 hotfix branch.

**1. The glutamate test uses D-glucose.** `DISSIPATION_RXNS["GLU"]` starts with `"D-Glucose": -1`
and the `DiReM` subset in `data/database/data.db` contains D-Glucose, not L-Glutamate. On BiGG
models the reaction is built as `glc__D_c + h2o_c -> akg_c + 2 h_c + nh3_c`, which is unbalanced
by C-1 H-5 O-2 N+1. memote's couple for this test is MNXM89557 (L-glutamate) -> MNXM20
(2-oxoglutarate). With an injected glutamate-generating reaction in textbook, 2.0.0 does not report
GLU; with `"L-Glutamate": -1` and the DiReM row changed to L-Glutamate it does.

**2. DMMQL8 runs backwards.** It is built as `2dmmq8_c -> 2dmmql8_c + 2 h_c`
(imbalance H+4). Q8H2 and MQL8 come out right (`q8h2_c -> q8_c + 2 h_c`) only because the
database rows named "Ubiquinone-8" and "Menaquinone-8" carry the reduced-form ids (BiGG `q8h2`,
`mql8`; KEGG C00390; MetaNetX MNXM191) - the labels are swapped consistently. The
2-demethylmenaquinone rows are labelled correctly, so the same convention reverses DMMQL8.
Fix: `{"2-Demethylmenaquinol-8": -1, "Hydrogen [H(+)]": 2, "2-Demethylmenaquinone-8": 1}`;
consider correcting the Q8/MK8 labels in the database at the same time.

**3. Only the first candidate id is tried.** In `check_metab_integration`, a substance with
several BiGG ids ("Ammonia" -> `nh3`, `nh4`) returns `None` as soon as the first id is missing
from the model. BiGG models that use `nh4_c` (textbook, iJO1366) therefore never get the GLU
test. Trying every candidate before giving up fixes it.

**4. CarveMe drafts get no tests.** With compartments `C_c`, `C_p`, `C_e` (CarveMe's SBML) and
metabolite ids `*_c`, `compartment=["c", "e"]` matches nothing: 0 of 15 dissipation reactions are
built and `find_egcs` returns `[]`, which reads as "no EGC". Resolving the id suffix from the
metabolites in the compartment, or warning when no test could be built, would avoid the silent pass.

**5. Bound scaling re-enables disabled reactions** (design choice, shared with memote).
`limit_bounds` gives every irreversible reaction (0, 1), including reactions fixed to (0, 0) and
backward-only reactions (-1000, 0), which become forward-only. iJO1366 has 10 reactions fixed to
zero; all seven EGCs refineGEMs reports in iJO1366 need SPODM switched back on. This is a
legitimate structural question, but it should be stated in the output.

## memote

**6. No tolerance in `detect_energy_generating_cycles`.** The test reports a cycle when
`solution.objective_value > 0.0`. On the CarveMe MG1655 draft, the NADH test gives 0 reactions on
a freshly loaded model and a 132-reaction "cycle" (objective 1.3e-18) if the model was optimised
once before, because `model.copy()` carries GLPK's warm-start basis. The module already defines
`TOLERANCE_THRESHOLD = 1e-07`; using it would make the result reproducible.

**7. Same bound relaxation** as item 5 (`close_boundaries_sensibly`, documented in its docstring).

**8. SBO terms count as annotations** in `find_components_without_annotation`: the 1,605 genes
of the CarveMe draft carry only `sbo` and are reported as annotated.

## Where to report

| Item | Project | Channel |
|---|---|---|
| 1-5 | refineGEMs (draeger-lab) | GitHub issue (bug template), PR against `dev` |
| 6-8 | memote (opencobra) | GitHub issue |
