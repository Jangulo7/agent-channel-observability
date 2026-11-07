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

.PHONY: help v2-env v2-env-dry v2-env-report v2-check v2-lint v2-type v2-test \
        v1-check v2-all prereg-check prereg-freeze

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
