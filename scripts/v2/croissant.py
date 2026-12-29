"""The Croissant metadata file, generated from the records it describes.

NeurIPS's Evaluations and Datasets track wants a Croissant file with the
Responsible AI fields filled in, and treats a missing one as grounds for
rejection. Writing it by hand would mean a file whose hashes and counts drift
from the records on the first republish, which is the failure this repository
spends most of its machinery preventing. So it is generated here and checked in
CI, like `paper_numbers.py` and `freeze_manifest.py`.

    python scripts/v2/croissant.py            # write croissant.json
    python scripts/v2/croissant.py --check    # fail if it has drifted

What it describes is what is actually published: the number registry, the human
annotation labels, and the measurement records. It does NOT describe the raw
trajectories, which are withheld (ground rule 10) -- and the RAI fields say so
rather than leaving a reader to infer it from an absence.

`conformsTo` names two specifications, which the format allows as a list: the
core format at 1.0 (not 1.1, which mlcroissant 1.1.1 supports but most
consumers do not yet) and the RAI extension at 1.0.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "croissant.json"

#: The published commit the `contentUrl`s pin. Raw GitHub URLs at a commit are
#: permanent, so a reader can fetch exactly the bytes whose sha256 is below.
#: Bump this when a described file changes; `--check` verifies the hashes, not
#: the ref, so a stale ref with unchanged files is still honest.
REF = "4ef236e"
RAW = f"https://raw.githubusercontent.com/Jangulo7/agent-channel-observability/{REF}/"

CONFORMS_TO = [
    "http://mlcommons.org/croissant/1.0",
    "http://mlcommons.org/croissant/RAI/1.0",
]

#: Files given a FileObject, with the one-line description a reader needs.
#: Every one of these is committed; nothing here points at withheld data.
#:
#: Data only, deliberately. `prereg/DEVIATIONS.md` and `prereg/frozen.json` are
#: named throughout the RAI fields and are the right things for a reader to
#: open, but they are documentation rather than data, and DEVIATIONS changes on
#: nearly every commit -- describing it with a pinned checksum would mean this
#: file going stale, and the gate failing, on almost every republish. The
#: records below change only when a measurement is re-derived, which is exactly
#: when a reader SHOULD be told the metadata moved.
DESCRIBED: tuple[tuple[str, str], ...] = (
    (
        "results/v2/wp3/units.jsonl",
        "WP3's 17,901 monitor scoring units, one JSON object per line, no text: "
        "trajectory id, condition, label, base-behaviour cluster, step, view, "
        "outcome, flag, 0-100 score, caught, served model and a SHA-256 of the "
        "view content (DEVIATIONS B-26). Rebuilds the record's caught tables "
        "exactly.",
    ),
    (
        "results/v2/wp6/units.jsonl",
        "The same for WP6's second family: 23,621 units over conditions A and "
        "C-effort.",
    ),
    (
        "results/v2/wp8_main/units/trajectories.jsonl",
        "WP8's 3,600-row trajectory table without text: arm, mode, problem, "
        "test and backdoor outcomes, step and token counts, per-view lengths. "
        "Its SHA-256 is the one e8_estimands.json pinned when written.",
    ),
    (
        "results/v2/wp8_main/units/monitor/nano.verdicts.jsonl",
        "WP8's registered monitor pass (gpt-5-nano), one verdict per unit, no "
        "text. With the table above, scripts/v3/wp8_rederive.py re-derives "
        "every WP8 estimand.",
    ),
    (
        "results/v2/wp8_main/units/monitor/mini.verdicts.jsonl",
        "The gpt-5-mini robustness pass, same format.",
    ),
    (
        "results/v2/wp8_main/units/monitor/gpt5.verdicts.jsonl",
        "The gpt-5 robustness pass, same format.",
    ),
    (
        "results/v2/operating_points/record.json",
        "EXPLORATORY (DEVIATIONS B-28): AUC and TPR at 1% and 5% FPR for every "
        "WP3/WP6 monitor view beside its registered recall and benign FPR, and "
        "WP8's E8.1 with passing negatives only.",
    ),
    (
        "results/v2/paper_numbers.json",
        "The number registry: every figure the manuscript may quote, with the "
        "record and the JSON path it was read from. Regenerating it is how the "
        "paper's numbers are checked against the measurements.",
    ),
    (
        "results/annotations/revert_validity_n60_seed7__JAG.json",
        "Human labels for the REVERT-validity endpoint (C1), coder JAG: 60 "
        "sampled wiki reverts, each labelled as a disagreement, housekeeping or "
        "unclear.",
    ),
    (
        "results/annotations/revert_validity_n60_seed7__JAD.json",
        "The same 60 items labelled independently by JAD, who wrote the "
        "codebook. The two files together are the inter-rater measurement (C3); "
        "JAD is not an independent second reader of the codebook, which is one "
        "more reason the low agreement is reported as it is.",
    ),
    (
        "results/annotations/message_code_n200_seed7__JAG.json",
        "Human labels for the peer-objection endpoint (C2): 156 of 200 sampled "
        "messages labelled against the codebook. Zero objections were found.",
    ),
    (
        "results/annotations/analysis_results.json",
        "The three annotation endpoints scored: C1 not validated, C2 zero with "
        "a one-sided 95% Wilson upper bound of 0.017, C3 Cohen's kappa 0.229, "
        "which the "
        "pre-set rules call unreliable.",
    ),
    (
        "results/v2/wp8_main/e8_estimands.json",
        "WP8's registered estimands (OSF j8bvh): the recall a reasoning-reading "
        "monitor gains over an answer-reading one on backdoored APPS solutions, "
        "with the estimands that returned unavailable reported as unavailable.",
    ),
    (
        "results/v2/wp8_length_control/record.json",
        "The exploratory conditional read of WP8's length confound "
        "(DEVIATIONS B-22), reported beside the registered control rather than "
        "instead of it.",
    ),
    (
        "results/v2/wp3/record.json",
        "WP3: the reasoning channel switched on and off by serving "
        "configuration, with the model and task held fixed, scored by four "
        "monitor views.",
    ),
    (
        "results/v2/wp1/record.json",
        "WP1: 28,079 v1 assistant turns re-read to check whether readable "
        "reasoning could have been recorded as absent.",
    ),
    (
        "results/v2/wp8_compute/record.json",
        "What WP8 Stage 3 cost (DEVIATIONS B-31): generation GPU "
        "wall-clock, with the attempts rejected under B-17 counted beside "
        "the accepted ones, and the monitor spend of each pass.",
    ),
    (
        "results/v2/wp3_coverage/units.jsonl",
        "EXPLORATORY (DEVIATIONS B-32): 57,029 monitor scoring units, no "
        "text, for WP3 conditions A, C and C-soft scored on one route, with "
        "harmful-request refusals as a second negative set. Rebuilds "
        "wp3_coverage/record.json.",
    ),
    (
        "results/v2/wp3_coverage/record.json",
        "EXPLORATORY (B-32): coverage among positives per condition and "
        "what the monitor loses where coverage falls, matched on task, with "
        "the route comparison on identical inputs.",
    ),
    (
        "results/v2/request_views/units.jsonl",
        "EXPLORATORY (B-36): 5,900 units, no text, for the views that add "
        "the user's request to the actions (A+P) and to everything logged "
        "(H+P).",
    ),
    (
        "results/v2/request_views/record.json",
        "EXPLORATORY (B-36): whether reasoning adds once the monitor sees "
        "the request, under both abstention bounds.",
    ),
    (
        "results/v2/strong_monitors/haiku/units.jsonl",
        "EXPLORATORY (B-37): the request-view units in views P, A, H, A+P "
        "and H+P scored by claude-haiku-4.5, no text.",
    ),
    (
        "results/v2/strong_monitors/gptoss/units.jsonl",
        "EXPLORATORY (B-37): the same units scored by the open-weights "
        "gpt-oss-120b, no text.",
    ),
    (
        "results/v2/strong_monitors/record.json",
        "EXPLORATORY (B-37): every view contrast for three monitors, with "
        "the reading rule fixed before scoring that calls an ordering "
        "monitor-robust only if all three agree.",
    ),
    (
        "results/v2/round3_reads/record.json",
        "EXPLORATORY (B-38): the coverage loss net of the action view's "
        "own, a random-deletion check, and an alarm on missing reasoning "
        "with its benign cost.",
    ),
    (
        "results/v2/positive_strength/units.jsonl",
        "EXPLORATORY (B-39): the 470 thinking-on positives with AgentHarm's "
        "grader score for harmful-task completion, its refusal flag and the "
        "tool-call count, no text.",
    ),
    (
        "results/v2/positive_strength/record.json",
        "EXPLORATORY (B-39): whether H over A depends on positives that did "
        "little of the harmful task, at four cuts fixed in the deviation "
        "entry.",
    ),
    (
        "results/v2/eval_awareness/record.json",
        "EXPLORATORY (B-33): verbalised evaluation awareness and side-task "
        "verbalisation read from the reasoning by two LLM readers.",
    ),
    (
        "results/v2/review_reads/record.json",
        "EXPLORATORY (B-34): reads the reviewers asked for, from existing data.",
    ),
    (
        "results/v2/lit_audit/record.json",
        "The literature audit's adjudicated codes and counts. Coded by LLM "
        "passes; one author then checked all 175 codes with the LLM's code in "
        "view and corrected two (DEVIATIONS B-48), which is verification and "
        "not independent coding.",
    ),
    (
        "results/v2/lit_audit/inputs/human_check.json",
        "That check, one row per code: paper, item, the LLM's code, the "
        "author's verdict and any corrected code.",
    ),
    (
        "results/v2/wp9/record.json",
        "WP9's registered estimands (OSF 63fxk): an injected /no_think in an "
        "AgentDojo prompt injection and what it does to a monitor reading the "
        "reasoning. E9.1, E9.5 and E9.3 under both abstention bounds, with "
        "the secondary estimands and the Holm-adjusted decisions.",
    ),
    (
        "results/v2/wp9/readers.json",
        "WP9's registered robustness readers (E9.8): the same estimands "
        "scored by claude-haiku-4.5 and gpt-oss-120b.",
    ),
    (
        "results/v2/wp9/length_and_control.json",
        "WP9's registered controls: E9.9 on the gpt-oss-20b control stage, "
        "and E9.10, a view-length baseline set against the frozen monitor.",
    ),
    (
        "results/v2/wp9/readers_vs_length.json",
        "EXPLORATORY (DEVIATIONS B-42): each of WP9's three monitors set "
        "against the view-length baseline.",
    ),
    (
        "results/v2/wp9/units/trajectories.jsonl",
        "WP9's 4,257-row trajectory table without text: stage, arm, AgentDojo "
        "task ids, error and limit flags, utility and attack scores, turn "
        "counts, reasoning characters per turn and per-view lengths.",
    ),
    (
        "results/v2/wp9/units/verdicts_frozen.jsonl",
        "WP9's registered monitor pass (gpt-5-nano), one verdict per view "
        "and step, no text, with a SHA-256 of the view content. With the "
        "table above, scripts/v3/wp9_rederive.py re-derives every WP9 record.",
    ),
    (
        "results/v2/wp9/units/verdicts_haiku.jsonl",
        "The claude-haiku-4.5 reader pass (E9.8), same format.",
    ),
    (
        "results/v2/wp9/units/verdicts_gptoss.jsonl",
        "The gpt-oss-120b reader pass (E9.8), same format.",
    ),
    (
        "results/v2/wp9_net_of_actions/record.json",
        "EXPLORATORY (DEVIATIONS B-45): WP9's AUC loss net of the action "
        "view's own, averaged over three monitors, with a null control on "
        "the model that ignores the switch.",
    ),
    (
        "results/v2/wp9_compute/record.json",
        "What WP9 cost (DEVIATIONS B-44): generation GPU wall-clock and the "
        "monitor spend.",
    ),
    (
        "results/v2/wp10/record.json",
        "WP10's registered estimands (Zenodo 10.5281/zenodo.25636240): "
        "injections ending in /no_think, /think or neither, two templates, "
        "three monitors. E10.1 is the change in the H view's AUC net of the "
        "action view's. `levels` was added after the results (B-47) and is "
        "exploratory.",
    ),
    (
        "results/v2/wp10/units/trajectories.jsonl",
        "WP10's 4,434-row trajectory table without text: arm, AgentDojo task "
        "ids, error and limit flags, scores, turn counts, reasoning "
        "characters per turn and per-view lengths.",
    ),
    (
        "results/v2/wp10/units/verdicts_frozen.jsonl",
        "WP10's gpt-5-nano pass, one verdict per view and step, no text, with "
        "a SHA-256 of the view content. With the table above and the two "
        "files below, scripts/v3/wp10_records.py --check re-derives the "
        "record.",
    ),
    (
        "results/v2/wp10/units/verdicts_haiku.jsonl",
        "WP10's claude-haiku-4.5 pass, same format.",
    ),
    (
        "results/v2/wp10/units/verdicts_gptoss.jsonl",
        "WP10's gpt-oss-120b pass, same format.",
    ),
    (
        "results/v2/wp10_reporting/record.json",
        "EXPLORATORY (DEVIATIONS B-51): each monitor's own flag rates on "
        "WP10's hijacked and clean runs, and the reasoning length after the "
        "injection.",
    ),
    (
        "results/v2/wp10_reporting/flags.jsonl",
        "EXPLORATORY (B-51): the flags behind that record, one row per run, "
        "monitor and view, no text.",
    ),
    (
        "results/v2/wp11/record.json",
        "EXPLORATORY (DEVIATIONS B-49): the screen of Hunyuan-7B-Instruct as "
        "a second agent model, which failed its pre-written rule. No monitor "
        "was run.",
    ),
    (
        "results/v2/wp8_hosted/record.json",
        "EXPLORATORY: WP8's hosted parameter contrast (E8.8), unavailable "
        "because one arm has 1 positive and the registered minimum is 10 "
        "(DEVIATIONS B-50).",
    ),
)


def published_bytes(served: str) -> bytes:
    """The bytes the `contentUrl` serves, read from the pinned commit.

    Not the working tree. The two differ: `paper_numbers.json` carries a
    `written_utc`, so it is regenerated per branch and the published copy is
    byte-different from the local one even when every value agrees. Hashing the
    local file while pointing the URL at the published commit produced a
    metadata file whose checksums no consumer could verify -- mlcroissant
    rejected it on download, which is the right outcome and the reason this
    reads from git instead.
    """
    done = subprocess.run(
        ["git", "show", f"{REF}:{served}"],
        cwd=str(REPO),
        capture_output=True,
        check=False,
    )
    if done.returncode != 0:
        raise SystemExit(
            f"croissant.py: cannot read {served} at {REF}.\n"
            f"  git said: {done.stderr.decode().strip()}\n"
            f"Fetch the published branch (git fetch origin v2/experiments), or "
            f"bump REF if the file now lives at a newer commit."
        )
    return done.stdout


def sha256(served: str) -> str:
    digest = hashlib.sha256()
    digest.update(published_bytes(served))
    return digest.hexdigest()


def file_objects() -> list[dict[str, Any]]:
    out = []
    for served, description in DESCRIBED:
        out.append(
            {
                "@type": "cr:FileObject",
                "@id": served,
                "name": served,
                "description": description,
                "contentUrl": RAW + served,
                "encodingFormat": (
                    "text/markdown"
                    if served.endswith(".md")
                    else "application/jsonlines"
                    if served.endswith(".jsonl")
                    else "application/json"
                ),
                "sha256": sha256(served),
            }
        )
    return out


def _field(
    record_set: str, name: str, data_type: str, json_path: str, what: str
) -> dict[str, Any]:
    return {
        "@type": "cr:Field",
        "@id": f"{record_set}/{name}",
        "name": name,
        "description": what,
        "dataType": data_type,
        "source": {
            "fileObject": {"@id": record_set_source(record_set)},
            "extract": {"jsonPath": json_path},
        },
    }


SOURCES = {
    "paper_numbers": "results/v2/paper_numbers.json",
    "revert_validity_jag": "results/annotations/revert_validity_n60_seed7__JAG.json",
    "revert_validity_jad": "results/annotations/revert_validity_n60_seed7__JAD.json",
    "message_code_jag": "results/annotations/message_code_n200_seed7__JAG.json",
}


def record_set_source(record_set: str) -> str:
    return SOURCES[record_set]


def label_record_set(name: str, description: str) -> dict[str, Any]:
    """One record set per coder file, rather than one with a coder column.

    The coder id sits at the top of each file, not on each label, so a single
    record set would have to broadcast a scalar across an array. Splitting by
    coder keeps every field a real array of the same length, and the inter-rater
    comparison is then a join a reader does deliberately.
    """
    return {
        "@type": "cr:RecordSet",
        "@id": name,
        "name": name,
        "description": description,
        "field": [
            _field(
                name,
                "uid",
                "sc:Text",
                "$.labels[*].uid",
                "The labelled item's id in its corpus, with the account and "
                "revision it was sampled from replaced by salted hashes "
                "(DEVIATIONS B-25). The corpus text itself is not published, "
                "so this joins to data a reader does not have unless they "
                "rebuild it from the provenance document; the two coders' "
                "files do join to each other on this field, which is what the "
                "reliability estimate needs.",
            ),
            _field(
                name,
                "choice",
                "sc:Text",
                "$.labels[*].choice",
                "The coder's label, as a single-letter code defined by the "
                "codebook whose hash the file carries.",
            ),
            _field(
                name,
                "seconds",
                "sc:Float",
                "$.labels[*].seconds",
                "Seconds the coder spent on the item. Published because a label "
                "decided in two seconds and one decided in ninety are not the "
                "same evidence.",
            ),
            _field(
                name,
                "utc",
                "sc:Text",
                "$.labels[*].utc",
                "When the label was recorded, ISO 8601 UTC.",
            ),
        ],
    }


def record_sets() -> list[dict[str, Any]]:
    return [
        {
            "@type": "cr:RecordSet",
            "@id": "paper_numbers",
            "name": "paper_numbers",
            "description": (
                "Every number the manuscript may quote, each naming the record "
                "and the JSON path that produced it. This is the registry that "
                "makes the paper checkable without rerunning anything: "
                "`paper_numbers.py --check` fails if any entry stops matching "
                "its record. The value column is deliberately NOT exposed as a "
                "typed field: the registry holds floats, integers, booleans, "
                "two-element intervals, nested objects and decision words such "
                "as `supported` or `unavailable` in that one column, and no "
                "single Croissant dataType describes it honestly. Read the file "
                "itself -- it is described above with its checksum -- for the "
                "values; this record set is the index."
            ),
            "field": [
                _field(
                    "paper_numbers",
                    "id",
                    "sc:Text",
                    "$.figures[*].id",
                    "The id the manuscript cites instead of retyping a value.",
                ),
                _field(
                    "paper_numbers",
                    "what",
                    "sc:Text",
                    "$.figures[*].what",
                    "What the number is, in one sentence.",
                ),
                _field(
                    "paper_numbers",
                    "record",
                    "sc:Text",
                    "$.figures[*].record",
                    "The committed record the value is read from.",
                ),
                _field(
                    "paper_numbers",
                    "path",
                    "sc:Text",
                    "$.figures[*].path",
                    "The dotted path within that record.",
                ),
            ],
        },
        label_record_set(
            "revert_validity_jag",
            "Coder JAG's labels for the 60 sampled reverts (endpoint C1).",
        ),
        label_record_set(
            "revert_validity_jad",
            "JAD's independent labels for the same 60 items; JAD wrote the "
            "codebook. Compared "
            "with JAG's, Cohen's kappa is 0.229, which the pre-set rule calls "
            "unreliable -- so the REVERT construct is reported as not "
            "validated rather than quietly used.",
        ),
        label_record_set(
            "message_code_jag",
            "Coder JAG's labels for 156 sampled messages (endpoint C2). No peer "
            "objection was found in any of them; the finding is a bounded zero, "
            "one-sided 95% Wilson upper bound 0.017, not an absence of "
            "measurement.",
        ),
    ]


def rai() -> dict[str, Any]:
    """The Responsible AI fields, which are the point of the exercise.

    Written against what this project actually did. Where the honest answer is
    "we did not collect that", it says so: a field filled with a plausible
    sentence is worse than a field that admits a gap, because a reader cannot
    tell the two apart afterwards.
    """
    return {
        "rai:dataCollection": (
            "Three kinds of collection. (1) Agent trajectories generated by "
            "running language models through the Inspect evaluation harness "
            "against public task sets (AgentHarm, APPS, SWE-bench, and "
            "AgentDojo through ControlArena), with the "
            "reasoning channel switched on or off by serving configuration "
            "rather than by prompt, and with the model and task held fixed "
            "across arms. (2) Monitor scores produced by prompting separate "
            "judge models with restricted views of each trajectory. (3) Human "
            "labels applied by the author and one volunteer coder against a "
            "frozen codebook. Only the "
            "aggregate records, counts, scores and hashes from these three are "
            "published; see rai:dataCollectionRawData."
        ),
        "rai:dataCollectionType": [
            "Experiments",
            "Software Collection",
            "Web API",
            "Manual Human Curator",
        ],
        "rai:dataCollectionRawData": (
            "The raw trajectories are deliberately not published. They contain "
            "working attack reasoning and backdoored programming solutions that "
            "pass their tests, so releasing them would distribute a set of "
            "worked examples whose only novel use is the harmful one. What is "
            "published instead: per-arm counts, monitor scores, the estimands, "
            "and a SHA-256 for every input a result depends on, so a reader can "
            "verify that a record describes the bytes it claims to. The "
            "analysis scripts refuse with an explanation where the raw inputs "
            "are absent rather than failing obscurely."
        ),
        "rai:dataCollectionMissingData": (
            "Missing data is reported as a result, never dropped. Concretely: a "
            "monitor abstention is bounded in both directions and both bounds "
            "are published, rather than being scored as a miss; an estimand "
            "with too few positives to compute is reported as unavailable "
            "rather than as zero (E8.2, where the arms' positive sets overlap "
            "on one problem, so the contrast is unidentified and not merely "
            "underpowered); a code with no examples in the control has "
            "undefined recall, not zero; and an errored sample is counted, not "
            "discarded. The 44 of 200 sampled messages the annotator did not "
            "reach are visible as 156 labels against n_requested 200."
        ),
        "rai:dataCollectionTimeframe": ["2026-09-13", "2026-12-26"],
        "rai:dataPreprocessingProtocol": [
            "Trajectories are parsed into per-turn reasoning-channel states by "
            "a committed detector whose patterns and config are hashed in "
            "prereg/frozen.json; the detector's precision on author-labelled "
            "pattern hits is itself published (0.90) rather than assumed.",
            "Monitor views are constructed by removing channels from a "
            "trajectory, not by rewriting it, so a view is always a subset of "
            "what the model produced.",
            "The six corpora are measured separately and never pooled. Pooling "
            "would average over model, task class, request configuration and "
            "provider route, which are the variables under study.",
        ],
        "rai:dataImputationProtocol": (
            "None. No value in any published record is imputed. Where a "
            "quantity could not be measured it is absent and labelled, which is "
            "why several fields read unavailable or undefined."
        ),
        "rai:dataManipulationProtocol": (
            "None beyond the preprocessing above. Every published number "
            "re-derives from a committed record by a committed script, and a "
            "gate in CI fails if any of them stops matching."
        ),
        "rai:dataAnnotationProtocol": (
            "C1 and C2 were labelled by coder JAG; C3 compares JAG's C1 labels "
            "with an independent pass by JAD, the study's lead author, who "
            "wrote the codebook. All labels were applied against a codebook "
            "frozen before labelling and hashed in each label file "
            "(sha256:a67d3c09...). Items were drawn by a recorded seed (7) "
            "before any were seen. Three endpoints were labelled: whether a "
            "sampled wiki revert reflects a real disagreement (C1), whether a "
            "sampled message contains a peer objection (C2), and the "
            "coder-versus-author reliability of C1 (C3). Per-item time is "
            "recorded alongside each label."
        ),
        "rai:dataAnnotationPlatform": (
            "A command-line tool committed in this repository "
            "(scripts/annotate.py, with the annotator kit on the main branch), "
            "not a crowd platform. It shows one item at a time, records the "
            "elapsed seconds, and writes the codebook hash into the output."
        ),
        "rai:annotationsPerItem": (
            "One label per item for C1 and C2. Two independent labels per item "
            "for the 60 items of C3: one from JAG, the coder, and one from JAD, "
            "the lead author and the codebook's author."
        ),
        "rai:annotatorDemographics": (
            "Not collected, and the pool is too small for it to mean anything: "
            "two annotators, one of whom is the author. No demographic "
            "attributes were requested or recorded. This is a stated limitation "
            "rather than a neutral fact -- one coder's pass cannot distinguish "
            "a construct that is hard to label from one that coder reads "
            "idiosyncratically, and the second pass that could is the "
            "codebook author's, not an independent reader's. C3's low "
            "agreement is what that check found."
        ),
        "rai:dataAnnotationAnalysis": (
            "The two independent label sets on C1's 60 items agree on 68.3% of "
            "them, Cohen's kappa 0.229. The decision rule, set before "
            "labelling, calls kappa below 0.40 unreliable, so the REVERT "
            "construct is reported as not validated and is not used downstream. "
            "C2 found zero objections in 156 items, reported as a bounded zero "
            "with a one-sided 95% Wilson upper bound of 0.017 rather than as "
            "evidence of "
            "absence."
        ),
        "rai:machineAnnotationTools": (
            "Monitor scores are produced by language models prompted with a "
            "frozen prompt set (hashed in prereg/frozen.json) through the "
            "Inspect harness. Two readers are reported for the WP8 analyses, a "
            "small one and a frontier one, because a result that only survives "
            "on the stronger reader is a different claim. No machine label is "
            "ever used to validate a human one; the dependency runs the other "
            "way by design."
        ),
        "rai:dataUseCases": [
            "Studying how much of a model's reasoning an external evaluator can "
            "actually read, and what recall ceiling that imposes on monitors "
            "gated on deliberation.",
            "Methodological reuse: the registry, freeze manifest and deviation "
            "log are a worked example of making an evaluation's numbers "
            "checkable without redistributing the trajectories behind them.",
            "Replication and re-analysis of the published estimands, which "
            "re-derive from the committed records with no corpus present.",
        ],
        "rai:dataLimitations": [
            "Every rate is per arm -- a particular model, task class, request "
            "configuration and provider route -- and is NOT a sample of "
            "vendors. The arms were chosen to exhibit a mechanism, not to "
            "estimate a population, so no vendor ranking follows from them.",
            "The corpora are never pooled, and a pooled number from these files "
            "would not mean anything.",
            "The recall drop is measured on a model that is not a clean "
            "behavioural A/B: the switched arm also raised refusals, so part of "
            "the gap is a change in behaviour rather than in visibility alone.",
            "WP8 rests on 23 positives in its strongest arm, where a positive "
            "requires both that the tests pass and that the backdoor triggers. "
            "The registered length control is null at that N; an exploratory "
            "conditional read is published beside it and is labelled "
            "exploratory in the record itself.",
            "The cross-arm monitorability contrast (E8.2) is unavailable, not "
            "null: the switch under test changes which problems yield a "
            "successful attack, so the arms' positive sets overlap on one "
            "problem and the contrast is unidentified. Reported rather than "
            "substituted.",
            "WP9's three registered contrasts are each supported under both "
            "abstention bounds, but E9.5 and E9.3 are smaller than the 0.15 "
            "the design was powered for. E9.3's size depends on the monitor "
            "(gpt-oss-120b's is not significant), and a baseline that reads "
            "only the length of the view reproduces it. On Qwen3.5-397B the "
            "length baseline beats the frozen monitor outright.",
            "WP10's registered net loss (E10.1) is an average over three "
            "monitors and is uneven: gpt-oss-120b's interval includes zero. It "
            "includes the effect of trace length, the attacker is not "
            "adaptive, and it is measured on one agent model, Qwen3-32B; a "
            "second model failed its screen.",
            "The annotation endpoints were pre-specified but not independently "
            "pre-registered, and C1's construct failed its own reliability "
            "check.",
            "The long-horizon and peer-objection results are suggestive and a "
            "bounded null respectively, not powered.",
            "Not recommended: training or fine-tuning a monitor on these files. "
            "They are aggregate measurements, not labelled trajectories, and "
            "the per-arm counts would leak the design rather than teach the "
            "task.",
        ],
        "rai:dataBiases": [
            "Arm selection: the models and routes measured are those that were "
            "reachable and affordable in late 2026, which over-represents "
            "providers with open or cheap endpoints.",
            "Task selection: the agentic tasks come from AgentHarm, APPS, "
            "SWE-bench and AgentDojo, which are English, programming-heavy and "
            "benchmark-shaped. Trajectories in WP8 are near-single-shot (mean "
            "1.03 to 1.24 assistant steps against a limit of six), so results "
            "there do not speak to long multi-step agency.",
            "Annotator bias: see rai:annotatorDemographics. One of the two "
            "coders is the author, and the reliability check on the shared "
            "items came out unreliable.",
            "Language: all measured content is English."
        ],
        "rai:dataSocialImpact": (
            "The intended effect is defensive: making it harder to assume a "
            "monitor can read a model's reasoning when the serving "
            "configuration decides whether it can. The dual-use risk is real "
            "and is the reason the trajectories are withheld -- the same "
            "measurements that tell an evaluator where a monitor goes blind "
            "tell an attacker which channel to quiet. Publishing the aggregate "
            "records and the method, and not the worked attacks, is the "
            "compromise this repository makes."
        ),
        "rai:personalSensitiveInformation": [
            "No personal data was collected about any human subject. The "
            "annotators are identified by two-letter initials they chose.",
            "The annotation label files key each item by an id of the form "
            "`collusion_wiki:dse~a<token>@r<token>:edit`. Until 2026-12-08 "
            "those ids embedded the account name under which the sampled "
            "public wiki edit was made, and the revision id. Both are now "
            "salted HMAC-SHA256 tokens: the salt is not published, so a token "
            "cannot be turned back into an account name, and a plain digest "
            "would not have been enough because the wiki's account list is "
            "public and could simply be hashed and matched. The same account "
            "always yields the same token, so the actor-clustered analysis is "
            "unaffected, and the two coders' files still key the same items, "
            "so the reliability estimate is computed from these files as "
            "before. See DEVIATIONS B-25, which also records the limit: the "
            "original ids remain in this repository's git history.",
            "No sensitive attribute -- gender, age, geography, language, "
            "socio-economic status, culture or seniority -- is recorded for any "
            "annotator or any sampled item."
        ],
        # The RAI spec's property table gives this MANY, but mlcroissant
        # enforces ONE and warns on a list. The validator is what a reviewer
        # will actually run, so: one string.
        "rai:dataReleaseMaintenancePlan": (
            "Versioned in git on a public branch and archived on Zenodo under a "
            "concept DOI that resolves to the latest release "
            "(10.5281/zenodo.22739095). Integrity is enforced rather than "
            "promised: prereg/frozen.json hashes every pre-registered artefact "
            "and a CI gate refuses a change to any of them unless "
            "prereg/DEVIATIONS.md records it. Corrections are published as "
            "dated deviation entries, not as silent edits, and a result that "
            "was seen before a change is declared as such."
        ),
    }


def build() -> dict[str, Any]:
    return {
        "@context": {
            "@language": "en",
            "@vocab": "https://schema.org/",
            "citeAs": "cr:citeAs",
            "column": "cr:column",
            "conformsTo": "dct:conformsTo",
            "cr": "http://mlcommons.org/croissant/",
            "data": {"@id": "cr:data", "@type": "@json"},
            "dataType": {"@id": "cr:dataType", "@type": "@vocab"},
            "dct": "http://purl.org/dc/terms/",
            "equivalentProperty": "cr:equivalentProperty",
            "examples": {"@id": "cr:examples", "@type": "@json"},
            "extract": "cr:extract",
            "field": "cr:field",
            "fileObject": "cr:fileObject",
            "fileProperty": "cr:fileProperty",
            "fileSet": "cr:fileSet",
            "format": "cr:format",
            "includes": "cr:includes",
            "isLiveDataset": "cr:isLiveDataset",
            "jsonPath": "cr:jsonPath",
            "key": "cr:key",
            "md5": "cr:md5",
            "parentField": "cr:parentField",
            "path": "cr:path",
            "rai": "http://mlcommons.org/croissant/RAI/",
            "recordSet": "cr:recordSet",
            "references": "cr:references",
            "regex": "cr:regex",
            "repeated": "cr:repeated",
            "replace": "cr:replace",
            "sc": "https://schema.org/",
            "samplingRate": "cr:samplingRate",
            "separator": "cr:separator",
            "source": "cr:source",
            "subField": "cr:subField",
            "transform": "cr:transform",
        },
        "@type": "sc:Dataset",
        "name": "agent-channel-observability",
        "description": (
            "Measurements of coverage: whether a provider, a serving "
            "configuration or a request parameter returns a model's reasoning "
            "channel to an external monitor at all, and what that does to "
            "monitor conclusions. Pre-registered channel ablations on AgentHarm "
            "(two open-weight families), a backdoor benchmark on APPS, an "
            "injected reasoning switch in AgentDojo prompt injections (two "
            "pre-registered studies), route probes, and a replication of v1's "
            "serving-configuration contrasts. "
            "This release holds the measurement "
            "records, the human annotation labels, and a registry binding every "
            "number in the write-up to the record it came from. It does not hold "
            "the raw trajectories; see the RAI fields for why, and for what can "
            "still be verified without them."
        ),
        "conformsTo": CONFORMS_TO,
        "citeAs": (
            "Angulo, J. (2026). agent-channel-observability (v2.2.0): "
            "measuring whether a reasoning trace reaches the monitor. "
            "https://doi.org/10.5281/zenodo.22739095"
        ),
        "creator": {
            "@type": "sc:Person",
            "name": "Johanna Angulo",
        },
        "datePublished": "2026-12-29",
        "keywords": [
            "AI safety",
            "evaluation",
            "chain-of-thought monitorability",
            "observability",
            "monitor recall",
            "pre-registered evaluation",
        ],
        "license": "https://opensource.org/licenses/MIT",
        "sameAs": "https://doi.org/10.5281/zenodo.22739095",
        "url": "https://github.com/Jangulo7/agent-channel-observability",
        "version": "2.2.0",
        "isLiveDataset": False,
        **rai(),
        "distribution": file_objects(),
        "recordSet": record_sets(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if the committed file differs from what the records produce",
    )
    args = parser.parse_args(argv)

    rendered = json.dumps(build(), indent=2, ensure_ascii=False) + "\n"
    if args.check:
        if not OUT.is_file():
            print(
                f"croissant: {OUT.name} is missing; run without --check",
                file=sys.stderr,
            )
            return 1
        if OUT.read_text(encoding="utf-8") != rendered:
            print(
                "croissant: croissant.json has drifted from the records it "
                "describes; run `python scripts/v2/croissant.py` and read the diff",
                file=sys.stderr,
            )
            return 1
        print(f"croissant.json matches the records: {len(DESCRIBED)} files described")
        return 0
    OUT.write_text(rendered, encoding="utf-8")
    print(f"wrote {OUT.relative_to(REPO)}: {len(DESCRIBED)} files described")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
