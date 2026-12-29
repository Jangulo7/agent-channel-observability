# `results/` — what is here, and which parts are frozen

Two generations of work share this directory, and a reader needs to know which
is which before reading a number out of it.

## v2 — the current study (`results/v2/`)

Everything the pre-registration at [osf.io/u6brn](https://osf.io/u6brn) governs.
Each work package has a directory with a schema-validated `record.json` and a
run `manifest.json`; `record_schema_v5.json` is the schema they all validate
against, and `paper_numbers.json` is the generated set of quotable figures,
each naming the record and path it was read from.

| Path | What |
| --- | --- |
| `v2/env/` | the serving battery: which vLLM build was approved, and why |
| `v2/wp0/` | monitor prompt development on the validation split |
| `v2/wp1/` | the validity audit of v1's classification, and the review sheets |
| `v2/wp2/` | the monitor re-analysis on v1's trajectories (input checks) |
| `v2/wp3/` | the powered channel ablation and the four serving conditions |
| `v2/wp6/` | the second model family |
| `v2/wp9/` | an injected reasoning switch in AgentDojo (OSF 63fxk); the paper's Study 1 |
| `v2/wp9_net_of_actions/` | exploratory: WP9's loss net of the action view (B-45) |
| `v2/wp10/` | the controlled follow-up (Zenodo 10.5281/zenodo.25636240); the paper's Study 2 |
| `v2/wp10_reporting/` | exploratory: Study 2's flag rates and reasoning length (B-51) |
| `v2/wp11/` | exploratory: a second agent model that failed its screen (B-49) |
| `v2/budget_ledger.jsonl` | one line per API call, append-only |
| `v2/paper_numbers.json` | every figure the manuscript may quote |

## v1 — frozen (`results/*.json`, `annotations/`, `validation/`, `monitor_*`, `swebench_longhorizon/`)

These are the records behind *Coverage, Not Faithfulness* v1.1.0, which has a
Zenodo DOI. **Ground rule 1: no file here is modified.** They are not legacy
clutter — v2 reads them as inputs:

- `observability_record_reasoning.json` and `turn_boundary_followup.json` are
  WP1's corpora and WP2's trajectories;
- `monitor_experiment_qwen3/` is the v1 monitor run WP2 re-analyses;
- `annotations/` and `validation/` carry the v1 inter-agent codebook results.

`config/v2/wp1.yaml`, `config/v2/env.yaml` and `src/channels_v2/wp_env.py` name
these paths directly, so moving one breaks the current study as well as the
published one.

## What is NOT here any more

v1's rendered figures (`figures/`, `figures_paper/`) were removed from
this repository on 2026-11-08. They are outputs rather than
records — `scripts/make_paper_figures.py` regenerates them from the records
above — and they describe v1's numbers, several of which v2 has since
corrected in interpretation (`prereg/DEVIATIONS.md`, the correction record in
`v2/wp1/record.json`). Keeping stale figures beside current records invites a
reader to quote the wrong one. v2's figures are generated from
`v2/paper_numbers.json` when the ablation lands.

The v1.1.0 release and its DOI are unaffected: they are immutable snapshots,
and nothing under this directory that v1 or v2 reads has been touched.
