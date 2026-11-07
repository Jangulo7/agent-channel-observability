"""v2 measurement code for *Coverage, Not Faithfulness*.

This package imports the v1 `channels` package but never edits it. v1 is frozen at
tag v1.1.0 (ground rule 1): every v2 artefact lands under `results/v2/`, and a
correction to a v1 number is a new v2 record that cites the v1 record it corrects.

The reason for a separate package rather than new modules inside `channels` is that
the v1 golden counts (0 of 661, 667 of 667, 0 of 625, 421 of 421) are a test of the
v1 code path. Re-running them through code that has been edited would test the edit,
not the reproduction.
"""

__all__ = ["__version__"]

#: v2 package version. Tracks the planned release tag, not the v1 project version.
__version__ = "2.0.0.dev0"
