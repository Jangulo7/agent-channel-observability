#!/usr/bin/env python3
"""Check the OSF registration, and re-derive its timestamp once it is public.

The ordering claim of spec §4 — no confirmatory call and no experimental GPU run
before the registration existed — is a comparison against one timestamp. While
the registration is pending approval the OSF API returns 401, so that timestamp
can only be read off the web page, which renders in the viewer's timezone. A
derived value is fine as long as it is labelled derived and re-checked.

    python scripts/v2/check_osf.py            # report, and compare against .env
    python scripts/v2/check_osf.py --against results/v2/wp2   # ordering check

Exit code 0 when the registration is reachable and consistent with `.env`, 1
when the API contradicts `.env` or a run outside WP-ENV started before the
registration, and 0 with a notice when the API is still closed, because an
embargoed registration is private until the embargo lifts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from channels_v2.provenance import REPO_ROOT

API = "https://api.osf.io/v2/registrations/{registration_id}/"


def fetch(registration_id: str, timeout: int = 60) -> dict[str, Any]:
    """Return the registration's attributes, or a mapping with `http_error`."""
    url = API.format(registration_id=registration_id)
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {"http_error": exc.code, "reason": str(exc.reason)}
    except Exception as exc:
        return {"http_error": None, "reason": repr(exc)}
    return dict((payload.get("data") or {}).get("attributes") or {})


def parse_utc(stamp: str) -> datetime:
    """Parse an ISO 8601 timestamp into an aware UTC datetime."""

    text = stamp.replace("Z", "+00:00")
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def manifests_under(root: Path) -> list[Path]:
    """Every run manifest under `root`."""
    return sorted(root.rglob("manifest.json")) if root.is_dir() else []


def ordering_violations(root: Path, registered: datetime) -> list[str]:
    """Runs under `root` that started before the registration existed.

    WP-ENV is exempt by design: §12's schedule puts the environment build and the
    model download in hours 0-3 and the pre-registration review at hours 6-7, so
    WP-ENV's GPU use necessarily precedes the registration. It verifies the
    machine and produces no trajectory, no label and no monitor verdict. Every
    other work package is not exempt.
    """
    violations: list[str] = []
    for path in manifests_under(root):
        manifest = json.loads(path.read_text(encoding="utf-8"))
        if str(manifest.get("work_package", "")).lower() == "wp-env":
            continue
        started = manifest.get("started_utc")
        if not started:
            continue
        if parse_utc(str(started)) < registered:
            violations.append(
                f"{path.relative_to(REPO_ROOT)}: {manifest.get('work_package')} "
                f"started {started}, before the registration at "
                f"{registered.isoformat().replace('+00:00', 'Z')}"
            )
    return violations


def main(argv: Sequence[str] | None = None) -> int:
    """Report the registration's state and check the ordering claim."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--against",
        type=Path,
        default=REPO_ROOT / "results" / "v2",
        help="directory of run manifests to check the ordering claim against",
    )
    args = parser.parse_args(argv)

    sys.path.insert(0, str(REPO_ROOT / "scripts" / "v2"))
    from wp_env import load_dotenv

    load_dotenv()
    registration_id = os.environ.get("OSF_REGISTRATION_ID")
    declared = os.environ.get("OSF_REGISTRATION_TIMESTAMP")
    source = os.environ.get("OSF_REGISTRATION_TIMESTAMP_SOURCE", "unstated")
    if not registration_id or not declared:
        print(
            "OSF_REGISTRATION_ID and OSF_REGISTRATION_TIMESTAMP are not set in "
            ".env; no record can support the ordering claim.",
            file=sys.stderr,
        )
        return 1

    url = os.environ.get("OSF_REGISTRATION_URL")
    print(f"registration : {registration_id} ({url})")
    print(f"declared     : {declared}  [{source}]")

    attributes = fetch(registration_id)
    status = 0
    if "http_error" in attributes:
        print(
            f"API          : closed ({attributes['http_error']} "
            f"{attributes['reason']}). Expected while the registration is "
            "embargoed; re-run this once the embargo lifts to replace the "
            "derived timestamp with the authoritative one."
        )
    else:
        registered = attributes.get("date_registered") or attributes.get("date_created")
        print(f"API          : open. title {attributes.get('title')!r}")
        print(f"API timestamp: {registered}")
        if registered and parse_utc(str(registered)) != parse_utc(declared):
            print(
                "MISMATCH: .env declares a different instant from the API. Update "
                "OSF_REGISTRATION_TIMESTAMP, set the source to `osf api`, and "
                "regenerate any record whose ordering check it changes.",
                file=sys.stderr,
            )
            status = 1

    violations = ordering_violations(args.against, parse_utc(declared))
    if violations:
        print("\nordering claim VIOLATED by:", file=sys.stderr)
        for line in violations:
            print(f"  - {line}", file=sys.stderr)
        status = 1
    else:
        checked = len(manifests_under(args.against))
        print(
            f"\nordering     : clear. {checked} manifest(s) under "
            f"{args.against.relative_to(REPO_ROOT)}; none outside WP-ENV started "
            "before the registration."
        )
    return status


if __name__ == "__main__":
    raise SystemExit(main())
