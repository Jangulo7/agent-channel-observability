"""Replace the account names inside published annotation ids with salted hashes.

The label files key each item by an id of the form

    collusion_wiki:<site>~<account>@<revision>:<kind>

where `<account>` is the name of the account that made a public wiki edit and
`<revision>` identifies that edit. Those are already public on the wiki the
items were sampled from, and no edit text is published -- but they are account
names rather than opaque ids, and publishing a sample of 111 of them says which
accounts a safety study looked at. So they are replaced.

    python scripts/v2/anonymise_annotation_uids.py          # rewrite, write the map
    python scripts/v2/anonymise_annotation_uids.py --check   # verify, needs no salt

**Salted, not plain.** A bare SHA-256 of an account name is reversible by
anybody who can list the wiki's accounts, which is anybody: hash the list, match
the digests, done. The salt in `.annotation_salt` is generated once and is
gitignored, so a published hash cannot be turned back into a name.

**What the scheme preserves, deliberately.**

* The same account always maps to the same token, so the actor-clustered
  sensitivity analysis still groups the items it grouped before.
* The revision is hashed *with* the account, so two edits by one account stay
  distinct items but neither can be looked up on the wiki. Keeping the
  revision number in the clear would have undone the whole exercise: a revision
  id resolves to its account in one click.
* The site and the item kind (`edit`, `summary`) stay readable. Neither
  identifies anybody and both are used in analysis.
* Inter-rater agreement joins the two coders' files on the id, so C3's kappa
  is computed from the published files exactly as before.

**What it costs.** Joining the labels back to the corpus needs the map in
`data/annotation_uid_map.json`, which is gitignored. That join is what produces
the clustered counts, so a reader without the corpus -- which is everybody,
since the corpus is withheld -- loses nothing they had. The author keeps it.
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[2]
SALT = REPO / ".annotation_salt"
MAP = REPO / "data" / "annotation_uid_map.json"

#: The label files. The codebook is deliberately NOT in this list, although two
#: of its worked examples quote a revision id in prose. Its hash is SHA-256 over
#: the canonicalised YAML, pinned in `config/channels.yaml` and compared by
#: `gates.codebook_drift` precisely so that editing the instrument fails the
#: build instead of silently changing what was measured -- and all three label
#: files record that hash as the instrument their labels were applied against.
#: Rewriting two strings of prose would break that chain for 2 names, against
#: 111 in the ids below. If those two should go as well it needs a codebook
#: version bump and a deviation entry, not a sed.
LABEL_FILES: tuple[str, ...] = (
    "results/annotations/revert_validity_n60_seed7__JAG.json",
    "results/annotations/revert_validity_n60_seed7__JAD.json",
    "results/annotations/message_code_n200_seed7__JAG.json",
)

#: `collusion_wiki:<site>~<account>@<revision>:<kind>`. The account may itself
#: contain `~` (one of them is `EN~2fSandBox`), so the site is matched as the
#: first run of lowercase letters and the account is everything up to the last
#: `@`.
UID = re.compile(
    r"^(?P<corpus>[a-z_]+):(?P<site>[a-z]+)~(?P<account>.+)"
    r"@(?P<rev>\d+):(?P<kind>\w+)$"
)

TOKEN_CHARS = 12

#: What an anonymised id must look like. `--check` uses this and not the salt:
#: a reviewer on a clone has no salt and should still be able to establish that
#: nothing published carries a name, which is the claim they care about.
HASHED = re.compile(
    r"^[a-z_]+:[a-z]+~a[0-9a-f]{12}@r[0-9a-f]{12}:\w+$"
)


def salt() -> bytes:
    if not SALT.is_file():
        raise SystemExit(
            f"{SALT.name} is missing. It is generated once and gitignored:\n"
            f"  python -c \"import secrets,pathlib;"
            f"pathlib.Path('.annotation_salt').write_text(secrets.token_hex(32))\"\n"
            "Without the original salt the published hashes cannot be "
            "reproduced, so do not regenerate it to re-run this script."
        )
    return SALT.read_text(encoding="utf-8").strip().encode()


def token(key: bytes, value: str) -> str:
    digest = hmac.new(key, value.encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()[:TOKEN_CHARS]


def anonymise(key: bytes, uid: str) -> str:
    """One id in, one id out, same shape."""
    match = UID.match(uid)
    if not match:
        raise SystemExit(f"anonymise: unrecognised id shape: {uid!r}")
    parts = match.groupdict()
    account = token(key, parts["account"])
    revision = token(key, f"{parts['account']}@{parts['rev']}")
    # `a` and `r` prefixes so a token can never be mistaken for the thing it
    # replaced: the revision pattern is `\d+`, and a 12-hex token comes out
    # all-digits about once in 220, which made the first version of this script
    # re-hash a handful of already-hashed ids and made --check unreliable.
    return (
        f"{parts['corpus']}:{parts['site']}~a{account}"
        f"@r{revision}:{parts['kind']}"
    )


def verify() -> int:
    """Establish from the published files alone that no name survives.

    Needs neither the salt nor the map, so it answers the same on a clone as it
    does here. Re-hashing to compare would have needed the salt and would have
    told a reviewer only that this machine agrees with itself.
    """
    offenders: dict[str, list[str]] = {}
    for name in LABEL_FILES:
        path = REPO / name
        loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        bad = [
            str(label["uid"])
            for label in loaded["labels"]
            if not HASHED.match(str(label["uid"]))
        ]
        if bad:
            offenders[name] = bad
    if offenders:
        for name, bad in offenders.items():
            print(
                f"{name}: {len(bad)} ids are not anonymised, e.g. {bad[0]!r}",
                file=sys.stderr,
            )
        return 1
    total = sum(
        len(json.loads((REPO / name).read_text(encoding="utf-8"))["labels"])
        for name in LABEL_FILES
    )
    print(
        f"no account names: all {total} ids across {len(LABEL_FILES)} label "
        "files are salted hashes"
    )
    return 0


def rewrite() -> int:
    key = salt()
    mapping: dict[str, str] = {}
    changed: list[str] = []

    for name in LABEL_FILES:
        path = REPO / name
        loaded: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        touched = False
        for label in loaded["labels"]:
            uid = str(label["uid"])
            if not UID.match(uid):
                continue
            new = anonymise(key, uid)
            if new != uid:
                mapping[new] = uid
                label["uid"] = new
                touched = True
        if touched:
            changed.append(name)
            path.write_text(
                json.dumps(loaded, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )

    if mapping:
        existing: dict[str, str] = {}
        if MAP.is_file():
            existing = json.loads(MAP.read_text(encoding="utf-8"))
        existing.update(mapping)
        MAP.parent.mkdir(parents=True, exist_ok=True)
        MAP.write_text(
            json.dumps(existing, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    print(
        f"rewrote {len(changed)} files, {len(mapping)} ids; "
        f"map at {MAP.relative_to(REPO)} (gitignored)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="fail if any published id is not a salted hash; needs no salt",
    )
    args = parser.parse_args(argv)
    return verify() if args.check else rewrite()


if __name__ == "__main__":
    raise SystemExit(main())
