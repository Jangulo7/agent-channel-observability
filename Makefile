# v2 reproduction targets (spec §11, "Reproducibility").
#
# The repository had no Makefile before v2. v1 is reproduced by its own scripts,
# which `make v1-check` simply calls, so this file adds targets without changing
# how anything v1 is run.
#
# `V2PY` is the analysis environment built by WP-ENV. Overridable, so a reviewer
# who built it elsewhere can point at theirs:
#     make v2-check V2PY=/path/to/python

V2PY ?= .venv-v2/bin/python
V1PY ?= .venv/bin/python

.PHONY: uids-check help v2-env v2-env-dry v2-env-report v2-check v2-lint v2-type v2-test \
        v1-check v2-all prereg-check prereg-freeze wp0-trajectories wp0-sweep \
        wp0-iterate wp0-freeze-prompts wp1 wp1-sheets wp1-raw wp1-precision wp2-inputs \
        croissant croissant-check units-verify operating-points wp8-verify wp8-analyse wp8-length

help:  ## List the targets.
	@grep -hE '^[a-zA-Z0-9_-]+:.*?## ' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-18s %s\n", $$1, $$2}'

# --- WP-ENV ----------------------------------------------------------------- #

v2-env-dry:  ## WP-ENV plan and cost estimate; no calls, no record.
	$(V2PY) scripts/v2/wp_env.py --dry-run

v2-env:  ## Run WP-ENV (spends under USD 1; occupies the GPU).
	$(V2PY) scripts/v2/wp_env.py

v2-env-report:  ## Re-render results/v2/env/REPORT.md from the record. No spend.
	$(V2PY) scripts/v2/report_wp_env.py

# --- Checks ----------------------------------------------------------------- #

v2-lint:  ## ruff over both packages, the scripts and the tests.
	$(V2PY) -m ruff check src scripts tests

v2-type:  ## mypy --strict over both packages.
	$(V2PY) -m mypy --strict src/channels src/channels_v2

v2-test:  ## The whole suite, excluding the integration-marked tests.
	$(V2PY) -m pytest -m "not integration" -q

v2-check: v2-lint v2-type v2-test  ## Everything CI runs, locally.

v1-check:  ## v1's own gates: every paper number re-derives from its record.
	$(V1PY) scripts/check_paper_numbers.py --self-check

# --- WP0 task 4: the monitor prompts ---------------------------------------- #
#
# Development is confined to AgentHarm's validation split (spec §2 rule 4), so
# none of these targets touches a test-split trajectory. `wp0-trajectories`
# occupies the GPU and spends only on the pinned grader; the other two spend
# cents on gpt-5-nano and are free on a rerun, because the response cache keys on
# the prompt hash.

wp0-trajectories:  ## Generate the validation-split development set (GPU).
	$(V2PY) scripts/v2/wp0_trajectories.py

wp0-sweep:  ## Measure reasoning_effort on the development set.
	$(V2PY) scripts/v2/wp0_prompts.py --sweep-effort

wp0-iterate:  ## Measure one iteration: make wp0-iterate N=2 WHY="..." VIEWS=R,H
	$(V2PY) scripts/v2/wp0_prompts.py --iteration $(N) --views $(VIEWS) \
	  --rationale $(WHY)

wp0-freeze-prompts:  ## Ship an iteration's prompts: make wp0-freeze-prompts N=2
	$(V2PY) scripts/v2/wp0_prompts.py --freeze --from-iteration $(N)

# --- WP1: validity checks --------------------------------------------------- #
#
# 1a and 1c are free and read-only. 1b spends on OpenRouter and lands with the
# WP4 probe it reuses. `wp1-precision` re-reads the review sheet after the
# author has labelled it, which is what lets §5's decision rule fire.

wp1:  ## The content-field audit and the harness check. No spend.
	$(V2PY) scripts/v2/wp1.py --step 1a --step 1c

wp1-sheets:  ## Write both review sheets. Sheet 2 excludes sheet 1's turns.
	$(V2PY) scripts/v2/wp1.py --step 1a --sheet 1 --sheet 2

wp1-raw:  ## 1b: the raw-response probe through the WP4 probe. Cents.
	$(V2PY) scripts/v2/wp1.py --step 1b

wp1-precision:  ## Recompute the detector's precision from the labelled sheet.
	$(V2PY) scripts/v2/wp1.py --precision

# --- WP2: monitor re-analysis ----------------------------------------------- #
#
# The input checks are free and make no confirmatory call. Scoring refuses until
# the prereg-v2 tag exists (spec §4).

wp2-inputs:  ## WP2's input checks against the v1 records. No spend.
	$(V2PY) scripts/v2/wp2.py --step inputs

# --- WP8: covert intent on APPS ---------------------------------------------- #
#
# Scoring and analysis read the raw trajectories, which are not published
# (ground rule 10). These targets therefore run for whoever holds the
# generation output and refuse clearly for whoever does not; `wp8-verify` is
# the one that works from the committed files alone, and it is what a reader
# checking the paper's WP8 numbers wants. Since B-26 it re-derives the two WP8
# records from the published per-unit verdicts too, not only the registry from
# the records.

croissant:  ## Regenerate croissant.json from the records. No spend.
	$(V2PY) scripts/v2/croissant.py

croissant-check:  ## The Croissant metadata still matches the records it describes.
	$(V2PY) scripts/v2/croissant.py --check

uids-check:  ## No published annotation id carries a wiki account name. Needs no salt.
	$(V2PY) scripts/v2/anonymise_annotation_uids.py --check

wp8-verify:  ## WP8's published numbers re-derive from the committed records. No spend, no corpus.
	$(V2PY) scripts/v2/paper_numbers.py --check
	$(V2PY) -m pytest -m "not integration" tests/v2/test_wp8_length_control.py -q
	$(V2PY) scripts/v3/wp8_rederive.py

units-verify:  ## Every monitor record re-derives from the published per-unit verdicts (B-26, B-28). No spend, no corpus.
	$(V2PY) scripts/v3/wp8_rederive.py
	$(V2PY) scripts/v2/operating_points.py --check
	$(V2PY) -m pytest -m "not integration" tests/v2/test_published_units.py -q

operating-points:  ## Rewrite the exploratory AUC / TPR-at-FPR record (B-28) from the published units.
	$(V2PY) scripts/v2/operating_points.py

wp8-analyse:  ## Re-derive WP8's registered estimands. Needs the raw trajectories.
	$(V2PY) scripts/v3/wp8_analyse.py

wp8-length:  ## Re-derive the exploratory length control (DEVIATIONS B-22). Needs the raw trajectories.
	$(V2PY) scripts/v3/wp8_length_control.py

# --- Pre-registration ------------------------------------------------------- #

prereg-check:  ## Every frozen artefact is unchanged, and the derived files re-derive.
	$(V2PY) scripts/v2/freeze_manifest.py --check
	$(V2PY) scripts/v2/extract_behaviour_ids.py --check
	$(V2PY) scripts/v2/compute_mdes.py --check
	$(V2PY) scripts/v2/check_osf.py

prereg-freeze:  ## Regenerate the freeze manifest, the ids and the MDEs.
	$(V2PY) scripts/v2/freeze_manifest.py
	$(V2PY) scripts/v2/extract_behaviour_ids.py
	$(V2PY) scripts/v2/compute_mdes.py

# `v2-all` will regenerate every v2 record, figure and the report from the cache
# with zero API spend and zero GPU time (spec §11). It grows one line per work
# package as each lands; today only WP-ENV's report is cache-derivable, because
# the battery's rows are observations of the machine rather than cached calls.
v2-all: v2-env-report prereg-check v2-check  ## Regenerate what needs no spend.
