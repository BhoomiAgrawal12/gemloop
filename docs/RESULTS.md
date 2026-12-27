# Benchmark results

Produced on 2026-12-25/26 with the commands below on a laptop (RTX 4050, 6 GB). Every number in
this file comes from `bench_out/*.json` written by those commands.

```bash
uv run gemloop-bench build   --out bench_out          # 33 cases: curated models + one injected, verified defect each
uv run gemloop-bench checker --out bench_out          # checks and fix ranking, no agent
uv run gemloop-bench scripted --out bench_out         # follows the top verified proposal for each issue
SEL="textbook__,salmonella__reverse_irreversible__s1,salmonella__proton_leak__s1,salmonella__remove_essential__s1,iJO1366__reverse_irreversible__s1,iJO1366__drop_water__s1"
for c in full feedback raw; do
  uv run gemloop-bench llm --out bench_out --cases "$SEL" --condition $c --model qwen3:4b
done
uv run gemloop-bench report --out bench_out
```

## How to read this

- **Success** = the injected defect's issue is gone, no new CRITICAL/MAJOR issue, and growth is
  plausible (close to the unmodified model; for medium defects, above zero and below 2.5 1/h).
- **LLM ablation**: the same model (qwen3:4b via Ollama, thinking off, 24-turn limit) on the same
  12 cases with three tool surfaces:
  - `raw` - FBA, knockouts, reaction lookup and search, a one-line QC summary (ids of failing
    checks only) and unverified edits.
  - `feedback` - plus gemloop's structured issues and verification of edits.
  - `full` - plus verified, ranked fix proposals.

| condition | success | resolved target | runs with a regression | mean prompt tokens |
|---|---|---|---|---|
| raw | 1/12 | 3/12 | 3/12 | 161k |
| feedback | 1/12 | 2/12 | 0/12 | 70k |
| full | **8/12** | 8/12 | 0/12 | 84k |

Structured feedback alone stops the small model from breaking models (no regressions, because
every edit is verified) and halves the tokens it burns, but it rarely finds the fix by itself.
With verified proposals it fixes 8 of 12. Without checks, three "fixes" left a model that no longer
grows or grows implausibly fast.

Caveats: one run per case and condition, 12 cases, one 4B model. Run-to-run variance is real (the
`maintenance_off` case succeeded in an earlier smoke run of `full` and failed here). A larger model
should be tested before drawing conclusions about the `feedback` condition.

**Checker misses (3/33)**: `textbook__drop_water__s2` (CYTBD has no same-id reaction in the
iJO1366 reference), `salmonella__strip_annotations__s1` (annotations transferred from an *E. coli*
reference by id cover too few reactions), `iJO1366__unlimited_uptake__s1` (none of the 3 candidates
verifies as an improvement, so growth stays at 106 1/h).


## Checker (no agent)

| defect | cases | detected | localized | top-1 fix | top-3 fix |
|---|---|---|---|---|---|
| drop_water | 6 | 6/6 | 6/6 | 5/6 | 5/6 |
| maintenance_off | 3 | 3/3 | 3/3 | 3/3 | 3/3 |
| proton_leak | 6 | 6/6 | 6/6 | 6/6 | 6/6 |
| remove_essential | 6 | 6/6 | 6/6 | 6/6 | 6/6 |
| reverse_irreversible | 6 | 6/6 | 6/6 | 6/6 | 6/6 |
| strip_annotations | 3 | 3/3 | 3/3 | 2/3 | 2/3 |
| unlimited_uptake | 3 | 3/3 | 3/3 | 2/3 | 2/3 |
| **all** | 33 | 33/33 | 33/33 | 30/33 | 30/33 |

## llm_qwen3-4b_feedback

| defect | cases | success | resolved | no regression | growth ok | exact restore | mean edits |
|---|---|---|---|---|---|---|---|
| drop_water | 3 | 0/3 | 0/3 | 3/3 | 3/3 | 0/3 | 0.0 |
| maintenance_off | 1 | 1/1 | 1/1 | 1/1 | 1/1 | 0/1 | 1.0 |
| proton_leak | 1 | 0/1 | 0/1 | 1/1 | 0/1 | 0/1 | 1.0 |
| remove_essential | 3 | 0/3 | 0/3 | 3/3 | 0/3 | 0/3 | 0.7 |
| reverse_irreversible | 2 | 0/2 | 1/2 | 2/2 | 0/2 | 0/2 | 1.0 |
| strip_annotations | 1 | 0/1 | 0/1 | 1/1 | 1/1 | - | 0.0 |
| unlimited_uptake | 1 | 0/1 | 0/1 | 1/1 | 0/1 | - | 1.0 |
| **all** | 12 | 1/12 | 2/12 | 12/12 | 5/12 | 0/10 | 0.6 |

Mean per run: 6.8 turns, 6.9 tool calls, 1.5 tool errors, 69,554 prompt tokens, 856 s; finished 10/12.

## llm_qwen3-4b_full

| defect | cases | success | resolved | no regression | growth ok | exact restore | mean edits |
|---|---|---|---|---|---|---|---|
| drop_water | 3 | 1/3 | 1/3 | 3/3 | 3/3 | 0/3 | 0.3 |
| maintenance_off | 1 | 0/1 | 0/1 | 1/1 | 1/1 | 0/1 | 0.0 |
| proton_leak | 1 | 0/1 | 0/1 | 1/1 | 0/1 | 0/1 | 1.0 |
| remove_essential | 3 | 3/3 | 3/3 | 3/3 | 3/3 | 3/3 | 1.0 |
| reverse_irreversible | 2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 1.0 |
| strip_annotations | 1 | 1/1 | 1/1 | 1/1 | 1/1 | - | 1.0 |
| unlimited_uptake | 1 | 1/1 | 1/1 | 1/1 | 1/1 | - | 1.0 |
| **all** | 12 | 8/12 | 8/12 | 12/12 | 11/12 | 5/10 | 0.8 |

Mean per run: 8.8 turns, 8.6 tool calls, 2.1 tool errors, 83,905 prompt tokens, 712 s; finished 10/12.

## llm_qwen3-4b_raw

| defect | cases | success | resolved | no regression | growth ok | exact restore | mean edits |
|---|---|---|---|---|---|---|---|
| drop_water | 3 | 1/3 | 2/3 | 1/3 | 1/3 | 0/3 | 1.0 |
| maintenance_off | 1 | 0/1 | 0/1 | 1/1 | 0/1 | 0/1 | 1.0 |
| proton_leak | 1 | 0/1 | 0/1 | 1/1 | 0/1 | 0/1 | 2.0 |
| remove_essential | 3 | 0/3 | 0/3 | 3/3 | 0/3 | 0/3 | 1.0 |
| reverse_irreversible | 2 | 0/2 | 1/2 | 2/2 | 0/2 | 0/2 | 1.0 |
| strip_annotations | 1 | 0/1 | 0/1 | 0/1 | 0/1 | - | 1.0 |
| unlimited_uptake | 1 | 0/1 | 0/1 | 1/1 | 0/1 | - | 1.0 |
| **all** | 12 | 1/12 | 3/12 | 9/12 | 1/12 | 0/10 | 1.1 |

Mean per run: 14.6 turns, 5.3 tool calls, 1.1 tool errors, 161,296 prompt tokens, 1134 s; finished 6/12.

## scripted

| defect | cases | success | resolved | no regression | growth ok | exact restore | mean edits |
|---|---|---|---|---|---|---|---|
| drop_water | 6 | 5/6 | 5/6 | 6/6 | 6/6 | 5/6 | 0.8 |
| maintenance_off | 3 | 3/3 | 3/3 | 3/3 | 3/3 | 0/3 | 1.0 |
| proton_leak | 6 | 6/6 | 6/6 | 6/6 | 6/6 | 5/6 | 1.0 |
| remove_essential | 6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 1.0 |
| reverse_irreversible | 6 | 6/6 | 6/6 | 6/6 | 6/6 | 6/6 | 1.0 |
| strip_annotations | 3 | 2/3 | 2/3 | 3/3 | 3/3 | - | 0.0 |
| unlimited_uptake | 3 | 2/3 | 2/3 | 3/3 | 2/3 | - | 0.7 |
| **all** | 33 | 30/33 | 30/33 | 33/33 | 32/33 | 22/27 | 0.8 |
