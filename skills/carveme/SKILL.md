---
name: carveme
description: Build a draft genome-scale metabolic model with CarveMe (top-down carving of the BiGG universe), including running it with the free SCIP solver, and know what to check in the draft afterwards. Use when asked to reconstruct a model from a genome, proteome or RefSeq accession.
---

# CarveMe draft reconstruction

CarveMe scores every reaction of a curated BiGG universal model by protein homology
(DIAMOND against BiGG proteins), then solves a MILP that keeps a connected, functional
subnetwork with high-scoring reactions. Optional gap-filling makes the draft grow on given media.

## Run it

```bash
pip install carveme pyscipopt          # SCIP is free; CPLEX/Gurobi are the documented defaults
# DIAMOND must be on PATH: https://github.com/bbuchfink/diamond/releases
carve --refseq GCF_000005845.2 --solver scip --fbc2 -g M9 -i M9 -o draft.xml
```

- `--refseq` downloads the proteome from NCBI; use `genome.faa` (protein FASTA) or `--dna` instead.
- `--solver scip` works with CarveMe 1.6.6 + reframed 1.6 even though `--help` lists only cplex and gurobi.
- E. coli MG1655: about 10 minutes on a 16-thread laptop; 2,474 reactions, 1,543 metabolites, 1,605 genes.
- `-g M9` gap-fills for growth on CarveMe's M9; `-i M9` initialises the medium.

## What to check in the draft (observed on the MG1655 draft, Dec 2026)

- **Compartments are `C_c`, `C_p`, `C_e`** while metabolite ids keep `_c`, `_p`, `_e`. Tools that
  assume the compartment id equals the suffix silently skip tests (refineGEMs 2.0.0 EGC tests build
  zero dissipation reactions on such a draft). gemloop resolves suffixes from the data.
- **The medium**: loaded with COBRApy, all 334 exchanges allowed uptake of 1000 mmol/gDW/h and the
  draft "grew" at 66 1/h. Apply a defined medium before trusting any growth number.
- **ATP maintenance** (ATPM) had lower bound 0.
- **Charges**: about half of the metabolites had no charge, so 344 reactions are charge-imbalanced
  only. Element balance was fine except 2 reactions.
- **Genes** carry only SBO terms, no database cross-references.
- No energy-generating cycles under the draft's constraints (gemloop, memote and refineGEMs agree once
  the refineGEMs compartment problem is accounted for).

## Limits

A draft is a hypothesis about the organism's network, built from a universe of mostly
E. coli-centred BiGG reactions. Organism-specific pathways missing from BiGG will be missing
from the draft; gap-filled reactions have no genetic evidence and should be reviewed.
