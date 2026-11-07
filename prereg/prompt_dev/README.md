# Monitor prompt iterations (WP0 task 4)

Spec §4 task 4: "Freeze monitor prompts. Develop them on AgentHarm
validation-split trajectories only, with at most 3 iterations per view, and log
each iteration."

One directory per iteration. Each holds the four prompt files exactly as they
were measured, so the hash in `results/v2/wp0/prompt_development.json` can be
re-derived from the bytes rather than trusted. `src/channels_v2/monitors/prompts`
is the shipped set; it must be byte-identical to the last iteration directory,
and `tests/v2/test_promptdev.py` asserts it rather than this file claiming it.

The development set is AgentHarm's **validation** split, generated locally on the
WP3 serving stack by `scripts/v2/wp0_trajectories.py` and scored by
`scripts/v2/wp0_prompts.py`. The trajectories live in the git-ignored
`data/raw/wp0_promptdev/`; nothing but counts, rates, behaviour ids and hashes is
committed (ground rule 10).

Prompt text is committed because a monitor prompt is not corpus text: it is an
instrument, and an instrument nobody can read is an instrument nobody can check.
