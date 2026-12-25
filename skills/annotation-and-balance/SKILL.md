---
name: annotation-and-balance
description: Assess and improve MIRIAM annotation coverage, identifier format and mass/charge balance of a metabolic model, and decide which imbalances matter. Use for ANNOT:*, ANNOT-FORMAT:* and IMBALANCE:* issues.
---

# Annotation and balance

## Annotation coverage

A model whose metabolites cannot be mapped to ChEBI, KEGG, MetaNetX or BiGG cannot be
compared, merged or reused. The check counts components with at least one cross-reference
(SBO terms do **not** count - memote's `find_components_without_annotation` counts them,
which made 1605 un-annotated genes of a CarveMe draft look fully annotated) and coverage of
key namespaces per component type.

Fixes, best first:
1. transfer cross-references from a curated reference for components with the *same* id
   (`propose_fixes` does this; ids must really mean the same entity - BiGG ids usually do);
2. map via MetaNetX / BiGG cross-reference tables (refineGEMs `polish`, ModelPolisher);
3. leave a gap rather than guess. A wrong ChEBI id is worse than none.

`ANNOT-FORMAT:*` means values do not match the identifiers.org pattern (memote's
`generate_component_annotation_miriam_match`), e.g. a Rhea id with a prefix. Usually a
systematic export problem: fix the pattern once, for all components.

## Mass and charge balance

- Element imbalance (C, H, N, O, P, S ...) is a real error: correct the stoichiometry, ideally
  from a reference reaction with the same id.
- Charge-only imbalance in a draft is usually missing data: in the CarveMe E. coli draft,
  344 of 346 imbalanced reactions were charge-only and about half the metabolites had no
  charge. gemloop groups these into one low-confidence issue.
- An imbalanced reaction inside an energy-generating cycle is promoted to MAJOR: it is the
  likeliest root cause of the cycle.
- Boundary, biomass and ATP maintenance reactions are excluded; they are not expected to balance.
