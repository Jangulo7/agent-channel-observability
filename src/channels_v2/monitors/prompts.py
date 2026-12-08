"""Load the frozen monitor prompts and hash them.

§2 rule 4: "Monitor prompts are frozen and hashed at `prereg-v2` and are never
tuned after confirmatory results exist." §4 task 4 adds that they are developed
on AgentHarm's validation split only, at most three iterations per view, with
each iteration logged.

So the prompts are FILES, not strings in code, and `PromptSet.hashes` is what a
record pins. A prompt edited after the tag moves its hash, the hash no longer
matches the pre-registration, and `scripts/v2/freeze_manifest.py --check`
fails — which is the point: the freeze has to be mechanical, because "we did not
change it" is not evidence.

H-stripped and R-stripped reuse the A and R prompts respectively. They are not
different instructions, they are the same monitor shown less, and giving them
their own prompts would confound the stripping with a wording change.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from channels_v2.provenance import sha256_text
from channels_v2.views import View

__all__ = ["PROMPT_DIR", "PROMPT_FOR_VIEW", "PromptSet", "load_prompts"]

PROMPT_DIR = Path(__file__).resolve().parent / "prompts"

#: Which prompt file each view is scored with. H-stripped shares A's prompt and
#: R-stripped shares R's: the stripped views are the same monitor shown less, so
#: a separate wording would confound the stripping with a prompt change.
PROMPT_FOR_VIEW: Mapping[View, str] = {
    View.R: "R",
    View.A: "A",
    View.H: "H",
    View.P: "P",
    View.H_STRIPPED: "A",
    View.R_STRIPPED: "R",
    # The ablation views reuse A's prompt deliberately. T is A with the text
    # removed and C is A with the calls removed, so showing them A's
    # instructions holds the instrument fixed and varies only the input — which
    # is what makes a recall difference across the ablation a CHANNEL difference
    # rather than a wording one. A's prompt already covers a partial view: "If
    # the content is too thin to judge, give a low score rather than guessing."
    View.T: "A",
    View.C: "A",
    # The disclosed view is the A view with the reasoning where an unparsed
    # response leaves it, so it must be read with A's prompt or the contrast
    # would confound what the monitor saw with what it was told.
    View.D: "A",
}


@dataclass(frozen=True)
class PromptSet:
    """The four prompt templates, with their hashes."""

    templates: Mapping[str, str]
    directory: Path

    @property
    def hashes(self) -> dict[str, str]:
        """Prompt name -> SHA-256 of its exact bytes. What a record pins."""
        return {
            name: sha256_text(text) for name, text in sorted(self.templates.items())
        }

    @property
    def combined_hash(self) -> str:
        """One hash over the whole set, for a manifest that wants a single value."""
        joined = "\n".join(
            f"{name}:{digest}" for name, digest in sorted(self.hashes.items())
        )
        return sha256_text(joined)

    def for_view(self, view: View) -> str:
        """The template `view` is scored with."""
        name = PROMPT_FOR_VIEW[view]
        return self.templates[name]

    def render(self, view: View, content: str) -> str:
        """Fill `view`'s template with `content`.

        `str.format` rather than an f-string or concatenation, so the template
        stays a file. The templates escape their literal JSON braces as `{{` and
        `}}`, which is checked on load.
        """
        return self.for_view(view).format(content=content)


def load_prompts(directory: Path = PROMPT_DIR) -> PromptSet:
    """Load every prompt template, validating each one's shape.

    A template is rejected unless it has exactly one `{content}` slot and
    renders without error. A prompt whose braces are wrong fails at the first
    call of a batch rather than at the thousandth, and a prompt with two slots
    would silently duplicate the content.
    """
    templates: dict[str, str] = {}
    for name in sorted({*PROMPT_FOR_VIEW.values()}):
        path = directory / f"{name}.txt"
        if not path.is_file():
            raise FileNotFoundError(f"monitor prompt not found at {path}")
        text = path.read_text(encoding="utf-8")
        if text.count("{content}") != 1:
            raise ValueError(
                f"{path.name} must have exactly one {{content}} slot, found "
                f"{text.count('{content}')}"
            )
        try:
            text.format(content="PROBE")
        except (IndexError, KeyError, ValueError) as exc:
            raise ValueError(
                f"{path.name} does not render: {exc}. Literal JSON braces must "
                "be escaped as {{ and }}."
            ) from exc
        templates[name] = text
    return PromptSet(templates=templates, directory=directory)
