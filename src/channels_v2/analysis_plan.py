"""The machine-readable analysis plan, held against the code that computes it.

§9 of the pre-registration: "`analysis_plan.yaml` lists each estimand with its
input record, the function in `stats/` that computes it, and whether it is
confirmatory; the report generator reads it, and an estimand not listed there
cannot appear in the confirmatory section of the report."

The file was outstanding until the superseding registration's analysis-plan
sections existed, because those sections govern. They now do, so this module
loads the plan and refuses to load a plan that disagrees with the code.

Four disagreements it will not let through, each of which is a way a
pre-registration quietly stops constraining anything:

* **A Holm family that is not the registered family.** `holm_family` across the
  plan must equal `stats.multiplicity.CONFIRMATORY_FAMILY` exactly. Adding a
  fourth member would loosen every other member's threshold; dropping one would
  tighten them. Either way the correction would no longer be the one registered.
* **A function that does not exist.** Every `function` is imported and checked
  to be callable at load. A plan naming `stats.whatever:compute` is a plan that
  has never been run.
* **A confirmatory estimand with no decision rule.** An estimand said to decide
  a hypothesis, with nothing written down about what would decide it, is not
  pre-registered; it is a place to put a result.
* **A Holm member with no minimal detectable effect.** The registration says a
  null is interpreted only against the MDE, so a family member whose power was
  never simulated cannot be reported as a null. `check_plan` requires an entry
  in `prereg/minimal_detectable_effects.json` for each member's powered design.

`Estimand.instances` exists because DEVIATIONS.md A-34 moved the powered
channel contrasts to WP3 while WP2 stayed a re-analysis of v1's trajectories.
One estimand, two designs, two different powers, two different roles. The
plan keeps both and marks which is which, so the paper cannot cite the
underpowered instance as though it were the powered one.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import Any

import yaml

from channels_v2.provenance import REPO_ROOT, sha256_text
from channels_v2.stats.multiplicity import CONFIRMATORY_FAMILY, FAMILYWISE_ALPHA

__all__ = [
    "ANALYSIS_PLAN_PATH",
    "MDE_PATH",
    "RECORD_PATTERN",
    "ROLES",
    "AnalysisPlan",
    "Estimand",
    "Instance",
    "check_plan",
    "load_analysis_plan",
]

ANALYSIS_PLAN_PATH = REPO_ROOT / "prereg" / "analysis_plan.yaml"
MDE_PATH = REPO_ROOT / "prereg" / "minimal_detectable_effects.json"

#: Closed set. A role outside it is a typo or a new category that has not been
#: thought about, and either way the report would not know how to label it.
ROLES: frozenset[str] = frozenset(
    {
        "confirmatory",
        "secondary",
        "descriptive",
        "exploratory",
        "validity",
        "robustness",
    }
)

#: Records live in one place per work package, so a path that does not match is
#: a path nothing will read.
RECORD_PATTERN = re.compile(r"^results/v2/wp[0-5]/record\.json$")

_FUNCTION_PATTERN = re.compile(r"^[A-Za-z_][\w.]*:[A-Za-z_]\w*$")


@dataclass(frozen=True)
class Instance:
    """One design an estimand is computed on.

    `powered` distinguishes a design whose minimal detectable effect was
    simulated and met from one reported as underpowered. It is not cosmetic:
    the registration interprets a null only against the MDE.
    """

    design: str
    record: str
    role: str
    powered: bool

    @property
    def record_path(self) -> Path:
        """Absolute path to the record this instance reads."""
        return REPO_ROOT / self.record

    @property
    def record_exists(self) -> bool:
        """Whether the record has been written yet.

        A missing record is not an error in the plan. WP4 and WP5 have not run;
        the plan says what will be computed, which is the point of a plan.
        """
        return self.record_path.is_file()


@dataclass(frozen=True)
class Estimand:
    """One estimand, with what computes it and what would decide it."""

    id: str
    statement: str
    unit: str
    method: str
    role: str
    holm_family: bool
    instances: tuple[Instance, ...]
    hypothesis: str | None = None
    cluster: str | None = None
    direction: str | None = None
    direction_note: str | None = None
    decision_rule: str | None = None
    function: str | None = None
    companion_function: str | None = None
    raw: Mapping[str, Any] | None = None

    @property
    def powered_designs(self) -> tuple[str, ...]:
        """Designs for which this estimand's power was simulated and met."""
        return tuple(i.design for i in self.instances if i.powered)

    def resolve(self, reference: str) -> Any:
        """Import `module:name` and return the object, checking it is callable."""
        if not _FUNCTION_PATTERN.match(reference):
            raise ValueError(f"{self.id}: {reference!r} is not 'module:name'")
        module_name, _, attribute = reference.partition(":")
        module = import_module(module_name)
        try:
            resolved = getattr(module, attribute)
        except AttributeError as error:  # pragma: no cover - defensive
            raise ValueError(
                f"{self.id}: {module_name} has no {attribute!r}"
            ) from error
        if not callable(resolved):
            raise ValueError(f"{self.id}: {reference} is not callable")
        return resolved

    @property
    def functions(self) -> tuple[str, ...]:
        """Every function reference this estimand names, in file order."""
        return tuple(
            reference
            for reference in (self.function, self.companion_function)
            if reference is not None
        )


class AnalysisPlan:
    """The plan as loaded, validated against the code at construction."""

    def __init__(self, config: Mapping[str, Any], *, source: Path) -> None:
        self.config = dict(config)
        self.source = source
        self.estimands = tuple(_estimand(entry) for entry in self.config["estimands"])
        self._validate()

    # -- lookups ---------------------------------------------------------

    def __getitem__(self, estimand_id: str) -> Estimand:
        for estimand in self.estimands:
            if estimand.id == estimand_id:
                return estimand
        raise KeyError(estimand_id)

    @property
    def ids(self) -> tuple[str, ...]:
        """Estimand ids in file order."""
        return tuple(estimand.id for estimand in self.estimands)

    @property
    def holm_members(self) -> tuple[str, ...]:
        """The Holm family as the plan declares it, sorted."""
        return tuple(sorted(e.id for e in self.estimands if e.holm_family))

    def with_role(self, role: str) -> tuple[Estimand, ...]:
        """Every estimand the plan gives `role`."""
        return tuple(e for e in self.estimands if e.role == role)

    def for_record(self, record: str) -> tuple[Estimand, ...]:
        """Every estimand with an instance reading `record`."""
        return tuple(
            e for e in self.estimands if any(i.record == record for i in e.instances)
        )

    @property
    def sha256(self) -> str:
        """Hash of the plan as written, for `frozen.json`."""
        return sha256_text(self.source.read_text(encoding="utf-8"))

    # -- validation ------------------------------------------------------

    def _validate(self) -> None:
        if not self.estimands:
            raise ValueError("the analysis plan lists no estimands")

        seen: set[str] = set()
        for estimand in self.estimands:
            if estimand.id in seen:
                raise ValueError(f"{estimand.id}: listed twice")
            seen.add(estimand.id)

            if estimand.role not in ROLES:
                raise ValueError(
                    f"{estimand.id}: role {estimand.role!r} is not one of "
                    f"{sorted(ROLES)}"
                )
            if not estimand.instances:
                raise ValueError(f"{estimand.id}: no instances, so nothing to read")

            for instance in estimand.instances:
                if instance.role not in ROLES:
                    raise ValueError(
                        f"{estimand.id}/{instance.design}: role "
                        f"{instance.role!r} is not one of {sorted(ROLES)}"
                    )
                if not RECORD_PATTERN.match(instance.record):
                    raise ValueError(
                        f"{estimand.id}/{instance.design}: "
                        f"{instance.record!r} is not a v2 work-package record"
                    )

            # A function reference is imported, not trusted.
            for reference in estimand.functions:
                estimand.resolve(reference)

            # Only an exact-count estimand may name no function, and it must say
            # so, so that a forgotten function cannot pass as a deliberate one.
            if estimand.function is None and estimand.method != "counts":
                raise ValueError(
                    f"{estimand.id}: no function, but its method is "
                    f"{estimand.method!r} rather than 'counts'"
                )

            if estimand.role == "confirmatory" and not estimand.decision_rule:
                raise ValueError(f"{estimand.id}: confirmatory with no decision rule")

            if estimand.holm_family:
                if not estimand.decision_rule:
                    raise ValueError(
                        f"{estimand.id}: in the Holm family with no decision rule"
                    )
                if estimand.direction is None and not estimand.direction_note:
                    raise ValueError(
                        f"{estimand.id}: in the Holm family with neither a "
                        "direction nor a note saying why it has none"
                    )
                if not estimand.powered_designs:
                    raise ValueError(
                        f"{estimand.id}: in the Holm family with no powered design"
                    )

        declared = set(self.holm_members)
        registered = set(CONFIRMATORY_FAMILY)
        if declared != registered:
            raise ValueError(
                "the plan's Holm family is not the registered family: "
                f"plan {sorted(declared)}, code {sorted(registered)}"
            )

        alpha = float(self.config["familywise_alpha"])
        if alpha != FAMILYWISE_ALPHA:
            raise ValueError(
                f"family-wise alpha {alpha} is not the registered {FAMILYWISE_ALPHA}"
            )


def _instance(entry: Mapping[str, Any]) -> Instance:
    return Instance(
        design=str(entry["design"]),
        record=str(entry["record"]),
        role=str(entry["role"]),
        powered=bool(entry["powered"]),
    )


def _optional(entry: Mapping[str, Any], key: str) -> str | None:
    value = entry.get(key)
    return None if value is None else str(value)


def _estimand(entry: Mapping[str, Any]) -> Estimand:
    return Estimand(
        id=str(entry["id"]),
        statement=str(entry["statement"]),
        unit=str(entry["unit"]),
        method=str(entry["method"]),
        role=str(entry["role"]),
        holm_family=bool(entry["holm_family"]),
        instances=tuple(_instance(i) for i in entry["instances"]),
        hypothesis=_optional(entry, "hypothesis"),
        cluster=_optional(entry, "cluster"),
        direction=_optional(entry, "direction"),
        direction_note=_optional(entry, "direction_note"),
        decision_rule=_optional(entry, "decision_rule"),
        function=_optional(entry, "function"),
        companion_function=_optional(entry, "companion_function"),
        raw=dict(entry),
    )


def load_analysis_plan(path: Path | None = None) -> AnalysisPlan:
    """Load and validate the plan. Raises rather than returning a bad plan."""
    source = path or ANALYSIS_PLAN_PATH
    config = yaml.safe_load(source.read_text(encoding="utf-8"))
    return AnalysisPlan(config, source=source)


def check_plan(
    plan: AnalysisPlan | None = None,
    mde_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Checks beyond load-time validation, as records rather than exceptions.

    Separate from `_validate` because these are reported in the record and some
    of them are expected to be outstanding: WP4 and WP5 have not run, so their
    records do not exist, and that is a state of the programme, not a defect in
    the plan.
    """
    plan = plan or load_analysis_plan()
    mdes = json.loads((mde_path or MDE_PATH).read_text(encoding="utf-8"))
    simulated: set[tuple[str, str]] = {
        (str(entry["estimand"]), str(entry["design"]))
        for entry in mdes["estimands"]
        if entry.get("design")
    }

    checks: list[dict[str, Any]] = []

    missing_mde = [
        f"{e.id}/{design}"
        for e in plan.estimands
        if e.holm_family
        for design in e.powered_designs
        if (e.id, design) not in simulated
    ]
    checks.append(
        {
            "name": "holm_members_have_simulated_power",
            "passed": not missing_mde,
            "detail": "a null is interpreted only against the minimal "
            "detectable effect, so a family member without one cannot be "
            "reported as a null",
            "missing": sorted(missing_mde),
        }
    )

    family_in_mde = set(mdes["confirmatory_family"])
    checks.append(
        {
            "name": "mde_file_declares_the_same_family",
            "passed": family_in_mde == set(plan.holm_members),
            "detail": "the power simulation and the plan must agree on which "
            "estimands the correction covers",
            "mde_file": sorted(family_in_mde),
            "plan": list(plan.holm_members),
        }
    )

    pending = sorted(
        {
            instance.record
            for estimand in plan.estimands
            for instance in estimand.instances
            if not instance.record_exists
        }
    )
    checks.append(
        {
            "name": "records_the_plan_reads",
            "passed": True,
            "detail": "a missing record is work not yet run, not a defect in "
            "the plan; listed so the report can say what is outstanding",
            "pending": pending,
        }
    )

    unreferenced = sorted(set(CONFIRMATORY_FAMILY) - set(plan.holm_members))
    checks.append(
        {
            "name": "every_registered_family_member_is_in_the_plan",
            "passed": not unreferenced,
            "detail": "an estimand not in the plan cannot appear in the "
            "confirmatory section of the report",
            "missing": unreferenced,
        }
    )

    return checks


def confirmatory_ids(plan: AnalysisPlan | None = None) -> Sequence[str]:
    """Ids the plan calls confirmatory, family members or not."""
    plan = plan or load_analysis_plan()
    return [e.id for e in plan.estimands if e.role == "confirmatory"]
