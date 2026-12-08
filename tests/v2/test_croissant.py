"""The Croissant file, and the RAI answers that must not quietly soften.

NeurIPS's Evaluations and Datasets track treats a missing or empty Croissant
file as grounds for rejection, so the file is generated from the records
(`scripts/v2/croissant.py`) and checked here rather than hand-maintained.

The structural tests are the cheap half. The half that matters is the RAI
fields: `rai:dataLimitations`, `rai:annotatorDemographics` and
`rai:personalSensitiveInformation` are where an author is most tempted to write
something smooth, and the tests below assert that the specific uncomfortable
facts are still in them. A limitations field that no longer says E8.2 is
unavailable has been improved into uselessness.

Validated externally with mlcroissant 1.1.1, which reports no errors and no
warnings:

    pip install mlcroissant
    mlcroissant validate --jsonld croissant.json

That is not run here, because mlcroissant is not a dependency of this project
and pulling it in would make the test suite need the network.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
from typing import Any

import pytest

from channels_v2.provenance import REPO_ROOT

CROISSANT = REPO_ROOT / "croissant.json"


def _doc() -> dict[str, Any]:
    if not CROISSANT.is_file():
        pytest.skip("croissant.json has not been written yet")
    loaded = json.loads(CROISSANT.read_text(encoding="utf-8"))
    assert isinstance(loaded, dict)
    return loaded


# --------------------------------------------------------------------------- #
# It re-derives, and it conforms
# --------------------------------------------------------------------------- #


def test_it_regenerates_from_the_records_it_describes() -> None:
    """The gate. A hand-edited Croissant file drifts on the first republish."""
    done = subprocess.run(
        ["python", "scripts/v2/croissant.py", "--check"],
        cwd=str(REPO_ROOT),
        capture_output=True,
        check=False,
        text=True,
    )
    assert done.returncode == 0, done.stdout + done.stderr


def test_it_declares_both_the_core_format_and_the_rai_extension() -> None:
    """RAI conformance is declared beside the core version, not instead of it.

    mlcroissant takes the first value it recognises as a CroissantVersion, so a
    list is allowed; a file claiming only RAI would validate as 0.8.
    """
    conforms = _doc()["conformsTo"]
    assert isinstance(conforms, list)
    assert "http://mlcommons.org/croissant/1.0" in conforms
    assert "http://mlcommons.org/croissant/RAI/1.0" in conforms


def test_the_required_dataset_properties_are_all_present() -> None:
    doc = _doc()
    for key in (
        "@context",
        "@type",
        "conformsTo",
        "description",
        "license",
        "name",
        "url",
        "creator",
        "datePublished",
        "distribution",
    ):
        assert key in doc, key
    assert doc["@type"] == "sc:Dataset"


def test_every_described_file_is_published_and_hashed_as_served() -> None:
    """The checksum must match the bytes the contentUrl serves, not the local file.

    These differ: `paper_numbers.json` carries a `written_utc` and is
    regenerated per branch, so the published copy is byte-different from the
    working tree even when every value agrees. The first version of this file
    hashed the working tree and mlcroissant rejected it on download.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "croissant_gen", REPO_ROOT / "scripts" / "v2" / "croissant.py"
    )
    assert spec and spec.loader
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)

    for obj in _doc()["distribution"]:
        served = obj["@id"]
        assert (REPO_ROOT / served).is_file(), served
        assert obj["contentUrl"].endswith(served), served
        digest = hashlib.sha256(gen.published_bytes(served)).hexdigest()
        assert obj["sha256"] == digest, served


# --------------------------------------------------------------------------- #
# The RAI fields, and the facts that have to stay in them
# --------------------------------------------------------------------------- #

#: Every property in the RAI 1.0 specification's table. Listed in full so that
#: dropping one is a test failure rather than an omission nobody notices.
RAI_FIELDS: tuple[str, ...] = (
    "rai:dataCollection",
    "rai:dataCollectionType",
    "rai:dataCollectionMissingData",
    "rai:dataCollectionRawData",
    "rai:dataCollectionTimeframe",
    "rai:dataPreprocessingProtocol",
    "rai:dataImputationProtocol",
    "rai:dataManipulationProtocol",
    "rai:dataReleaseMaintenancePlan",
    "rai:personalSensitiveInformation",
    "rai:dataAnnotationProtocol",
    "rai:dataAnnotationPlatform",
    "rai:dataAnnotationAnalysis",
    "rai:annotationsPerItem",
    "rai:annotatorDemographics",
    "rai:machineAnnotationTools",
    "rai:dataSocialImpact",
    "rai:dataBiases",
    "rai:dataLimitations",
    "rai:dataUseCases",
)


def test_every_rai_field_in_the_specification_is_answered() -> None:
    doc = _doc()
    missing = [f for f in RAI_FIELDS if f not in doc]
    assert not missing, missing


#: Two RAI fields take short controlled values rather than prose: the
#: collection types come from the specification's own vocabulary ("Web API"),
#: and the timeframe is a pair of dates.
RAI_CONTROLLED: frozenset[str] = frozenset(
    {"rai:dataCollectionType", "rai:dataCollectionTimeframe"}
)


def test_no_rai_field_is_empty_or_a_placeholder() -> None:
    """An RAI field filled with nothing is worse than an absent one: it reads
    as answered."""
    doc = _doc()
    for field in RAI_FIELDS:
        value = doc[field]
        values = value if isinstance(value, list) else [value]
        assert values, field
        floor = 4 if field in RAI_CONTROLLED else 40
        for item in values:
            assert isinstance(item, str), (field, item)
            assert len(item) >= floor, (field, item)
            assert "TODO" not in item and "TBD" not in item, field


def _text(doc: dict[str, Any], field: str) -> str:
    value = doc[field]
    return " ".join(value) if isinstance(value, list) else str(value)


def test_the_limitations_still_carry_the_findings_that_hurt() -> None:
    """The caveats the paper may not drop, asserted where a reader will look.

    Each of these is a thing the project measured and would rather not have to
    say. They are the reason the field is worth reading at all.
    """
    limits = _text(_doc(), "rai:dataLimitations")
    assert "unavailable, not null" in limits  # E8.2 is unidentified
    assert "never pooled" in limits
    assert "not a sample of" in limits.lower()  # per arm, not per vendor
    assert "23 positives" in limits  # WP8's N, stated not buried
    assert "exploratory" in limits  # the B-22 read's standing


def test_missing_data_is_described_as_a_result_not_an_absence() -> None:
    missing = _text(_doc(), "rai:dataCollectionMissingData")
    assert "unavailable rather than as zero" in missing
    assert "abstention" in missing
    assert "undefined recall, not zero" in missing


def test_the_withheld_trajectories_are_declared_with_their_reason() -> None:
    """A reader must not have to infer the absence from a 404."""
    raw = _text(_doc(), "rai:dataCollectionRawData")
    assert "not published" in raw
    assert "backdoored" in raw
    assert "SHA-256" in raw


def test_the_annotator_answer_admits_the_pool_is_the_author() -> None:
    """The honest answer to a demographics field nobody collected."""
    who = _text(_doc(), "rai:annotatorDemographics")
    assert "Not collected" in who
    assert "author" in who


def test_the_wiki_account_names_in_the_label_ids_are_disclosed() -> None:
    """The label files key items by an id embedding a public wiki account name.

    Already public, and no edit text is published, but it is an account name
    rather than an opaque id, and a reader deciding whether to redistribute
    these files needs to know that before they do.
    """
    personal = _text(_doc(), "rai:personalSensitiveInformation")
    assert "account name" in personal
    assert "collusion_wiki" in personal


def test_the_kappa_that_failed_is_in_the_annotation_analysis() -> None:
    analysis = _text(_doc(), "rai:dataAnnotationAnalysis")
    assert "0.229" in analysis
    assert "not validated" in analysis


# --------------------------------------------------------------------------- #
# The record sets
# --------------------------------------------------------------------------- #


def test_every_field_names_a_source_and_an_atomic_type() -> None:
    for record_set in _doc()["recordSet"]:
        assert record_set["field"], record_set["@id"]
        for field in record_set["field"]:
            atomic = {"sc:Text", "sc:Float", "sc:Integer", "sc:Boolean"}
            assert field["dataType"] in atomic, field["@id"]
            source = field["source"]
            assert "fileObject" in source and "jsonPath" in source["extract"]
            assert field["@id"].startswith(record_set["@id"] + "/")


def test_the_heterogeneous_value_column_is_not_declared_as_a_type() -> None:
    """`paper_numbers.json`'s value column holds floats, integers, booleans,
    intervals, nested objects and decision words at once. Declaring it as any
    one dataType would be a lie that mlcroissant catches at load time, so the
    record set indexes the registry and the file itself carries the values."""
    ids = {
        field["@id"]
        for record_set in _doc()["recordSet"]
        for field in record_set["field"]
    }
    assert "paper_numbers/value" not in ids
    assert "paper_numbers/id" in ids


def test_each_coder_gets_a_record_set_so_no_scalar_is_broadcast() -> None:
    """The coder id sits at file level, not on each label, so one record set
    with a coder column would have to broadcast a scalar across an array."""
    ids = {record_set["@id"] for record_set in _doc()["recordSet"]}
    assert {"revert_validity_jag", "revert_validity_jad"} <= ids
