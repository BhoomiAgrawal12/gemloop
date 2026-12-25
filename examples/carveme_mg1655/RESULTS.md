# CarveMe draft of E. coli MG1655: assessment and curation

## 1. Draft assessment

2474 reactions, 1543 metabolites, 1605 genes; compartments ['C_c', 'C_e', 'C_p']. Assessment took 21 s.

| severity | issue | title |
|---|---|---|
| MAJOR | `GROWTH:ATPM_UNCONSTRAINED` | ATP maintenance reaction ATPM is not enforced |
| MAJOR | `GROWTH:TOO_HIGH` | Predicted growth rate 66 1/h is implausibly high |
| MODERATE | `ANNOT-FORMAT:reactions:rhea` | 65 reactions have malformed rhea identifiers |
| MODERATE | `ANNOT:genes` | 1605 of 1605 genes have no cross-references |
| MODERATE | `ANNOT:reactions` | 484 of 2474 reactions have no cross-references |
| MODERATE | `IMBALANCE:CHARGE` | 344 internal reactions are charge-imbalanced only |
| MODERATE | `IMBALANCE:DHBSZ3FEabcpp` | DHBSZ3FEabcpp is mass-imbalanced |

Energy-generating cycles: gemloop [], refineGEMs [], memote []. refineGEMs builds none of its 15 tests on this draft (compartments `C_c`/`C_e`), so its empty list is not evidence; see docs/upstream-notes.md.

Growth on refineGEMs media: {'M9': 0.0, 'M9 (anaerobic)': 0.0, 'M9: default-medium nutrients absent': 'EX_12ppd__R_e, EX_12ppd__S_e, EX_14glucan_e, EX_15dap_e, EX_23camp_e, EX_23ccmp_e, EX_23cgmp_e, EX_23cump_e, EX_23dappa_e, EX_25dkglcn_e, EX_26dap__M_e, EX_2ddglcn_e, EX_2pg_e, EX_34dhpac_e, EX_3amp_e', 'LB': 5.1899, 'LB (anaerobic)': 3.8805}

## 2. Verified curation (scripted agent, reference iJO1366)

| step | issue | action | resolved |
|---|---|---|---|
| 1 | `GROWTH:ATPM_UNCONSTRAINED` | Enforce ATP maintenance on ATPM: lower bound 3.15 (value used in iJO1366). | GROWTH:ATPM_UNCONSTRAINED |
| 2 | `GROWTH:TOO_HIGH` | Apply the default medium of iJO1366 (23 of 25 components map to this model). | GROWTH:TOO_HIGH |
| 3 | `ANNOT-FORMAT:reactions:rhea` | no improving candidate | - |
| 4 | `ANNOT:genes` | no improving candidate | - |
| 5 | `ANNOT:reactions` | no improving candidate | - |
| 6 | `IMBALANCE:CHARGE` | no improving candidate | - |
| 7 | `IMBALANCE:DHBSZ3FEabcpp` | no improving candidate | - |

Objective: 66.00 1/h before, 0.940 1/h after (2 applied edits). Remaining: {'CRITICAL': 0, 'MAJOR': 0, 'MODERATE': 5, 'INFO': 0}.

Exported: mg1655_draft_r2.xml, changelog.json, replay.py, final_report.json (in `out/curated/`).

## 3. Draft vs. the curated model of the same strain (iJO1366)

- Reactions: draft 2474, iJO1366 2583, shared ids 2005.
- Shared reactions with a different reversibility: 56 (e.g. 5DGLCNR, 5DGLCNt2rpp, ACACt2pp, ACOAD1f, ACt2rpp, ADEt2rpp, AKGt2rpp, ALLTNt2rpp).
- iJO1366 objective on its own medium: 0.982 1/h; curated draft: 0.940 1/h.

## 4. A masked cycle in iJO1366, exported for Cytoscape

Under its published constraints iJO1366 has no EGC (gemloop: []). Re-enabling the disabled reactions gives ['ACCOA', 'ATP', 'CTP', 'GTP', 'ITP', 'PROTON', 'UTP']; the ATP cycle runs through ATPS4rpp, MDH, MOX, NADH17pp, QMO3, SPODM and is held back only by SPODM. Network: `networks/EGC-MASKED_ATP.cyjs`.
