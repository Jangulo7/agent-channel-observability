"""The published label ids carry no account names, and still join.

`scripts/v2/anonymise_annotation_uids.py` replaced the wiki account and revision
inside each published id with a salted hash. These tests hold that line: an id
that slipped through in the old shape, or a rewrite that broke the join the
reliability estimate is computed from, fails here.

Everything below works on a clone, where neither the salt nor the map exists.
Only the round-trip test needs the salt, and it skips without it.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
ANNOTATIONS = REPO / "results" / "annotations"

REVERT_JAG = ANNOTATIONS / "revert_validity_n60_seed7__JAG.json"
REVERT_JAD = ANNOTATIONS / "revert_validity_n60_seed7__JAD.json"
MESSAGE_CODE = ANNOTATIONS / "message_code_n200_seed7__JAG.json"
LABEL_FILES = (REVERT_JAG, REVERT_JAD, MESSAGE_CODE)

#: What a published id must look like now: site, then an `a`-prefixed account
#: token, then an `r`-prefixed revision token, then the item kind. The prefixes
#: exist so a token can never be read back as the number it replaced.
HASHED = re.compile(
    r"^[a-z_]+:[a-z]+~a[0-9a-f]{12}@r[0-9a-f]{12}:(edit|summary)$"
)

#: An unhashed revision ended in `@<digits>`. Nothing published may still match.
RAW_REVISION = re.compile(r"~[^@]*@\d+:")


def uids(path: Path) -> list[str]:
    loaded = json.loads(path.read_text(encoding="utf-8"))
    return [str(label["uid"]) for label in loaded["labels"]]


@pytest.mark.parametrize("path", LABEL_FILES, ids=lambda p: p.name)
def test_every_published_id_is_hashed(path: Path) -> None:
    bad = [uid for uid in uids(path) if not HASHED.match(uid)]
    assert not bad, f"{path.name} carries {len(bad)} unhashed ids, e.g. {bad[:2]}"


@pytest.mark.parametrize("path", LABEL_FILES, ids=lambda p: p.name)
def test_no_account_name_survives_anywhere_in_the_file(path: Path) -> None:
    """Not just the id field: the whole file, in case a name sits in a note."""
    text = path.read_text(encoding="utf-8")
    assert not RAW_REVISION.search(text), (
        f"{path.name} still contains something shaped like an account and "
        "revision; the published files must carry neither"
    )


def test_the_two_coders_still_join_on_every_item() -> None:
    """C3's kappa is computed over this intersection, so it must stay whole."""
    a, b = set(uids(REVERT_JAG)), set(uids(REVERT_JAD))
    assert len(a) == 60 and len(b) == 60
    assert a == b, f"the coders now share {len(a & b)} of 60 ids, not all 60"


def test_hashing_is_injective_on_accounts() -> None:
    """One account, one token: the actor-clustered read groups by this."""
    tokens: set[str] = set()
    for path in LABEL_FILES:
        for uid in uids(path):
            match = re.search(r"~a([0-9a-f]{12})@", uid)
            assert match
            tokens.add(match.group(1))
    items = sum(len(uids(p)) for p in LABEL_FILES)
    assert len(tokens) < items, "every item has its own token; grouping is lost"
    assert len(tokens) > 1, "all items share one token; grouping is meaningless"


def test_an_item_token_is_unique_per_item() -> None:
    """Two edits by one account must stay two items."""
    for path in LABEL_FILES:
        seen = uids(path)
        assert len(set(seen)) == len(seen), f"{path.name} has duplicate ids"


def test_the_salt_and_the_map_can_never_be_committed() -> None:
    """The scheme is only worth anything while these two stay out of the repo."""
    for name in (".annotation_salt", "data/annotation_uid_map.json"):
        done = subprocess.run(
            ["git", "check-ignore", name],
            cwd=str(REPO), capture_output=True, check=False,
        )
        assert done.returncode == 0, f"{name} is not gitignored"
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", name],
            cwd=str(REPO), capture_output=True, check=False,
        )
        assert tracked.returncode != 0, f"{name} is tracked and must not be"


def test_the_codebook_is_deliberately_out_of_scope() -> None:
    """Two of its examples quote a revision id, and it stays that way.

    Its hash is pinned in config/channels.yaml and compared by the drift gate so
    that editing the instrument fails the build; all three label files record
    that hash as what their labels were applied against. Rewriting it to tidy
    two strings would break that chain. The script has to say so.
    """
    source = (REPO / "scripts" / "v2" / "anonymise_annotation_uids.py").read_text(
        encoding="utf-8"
    )
    assert "codebook is deliberately NOT in this list" in source
    assert "config/channels.yaml" in source


def test_a_published_id_round_trips_through_the_map() -> None:
    salt = REPO / ".annotation_salt"
    mapping = REPO / "data" / "annotation_uid_map.json"
    if not (salt.is_file() and mapping.is_file()):
        pytest.skip("the salt and the map are gitignored; absent on a clone")
    loaded: dict[str, str] = json.loads(mapping.read_text(encoding="utf-8"))
    for path in LABEL_FILES:
        for uid in uids(path):
            assert uid in loaded, f"{uid} is published but not in the map"
            assert RAW_REVISION.search(loaded[uid] + ":"), (
                "the map should hold the original id, which had a revision"
            )
