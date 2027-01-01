"""What a study's multiverse contains (CIP-0023, Phase 3).

A study may declare its analysis choices in one file, beside its variants::

    # _data/10_multiverse/choices.yml
    choices:
      - id: clusters
        kind: branch
        stage: 03_cluster
        parameter: n_vq
        values:
          - {value: 60, name: k60}
          - {value: 75}
      - id: threshold
        kind: within
        stage: 10_arms
        parameter: thresholds
        primary: 0.5
        values: [{value: 0.4}, {value: 0.5}]
    products:
      cross_cutting: {choices: [clusters, threshold], results_each: 2}

A ``branch`` choice takes one value per run, so each combination has a variant
folder. A ``within`` choice is a list that a stage works through in one pass.

:func:`multiverse_grid` works out the branches and the size of each product from
the file's contents alone. :func:`compare_choices` checks the file against a
study, and says where ``variants.yml`` or a stage's parameters differ from it.
Nothing here writes to the study.
"""

from __future__ import annotations

import itertools
import math
import os
from dataclasses import dataclass, field as dc_field
from pathlib import Path
from typing import Any, Iterator, Mapping, Sequence

import yaml

from referia.assess.variants import (
    DEFAULT_VARIANTS_FILE,
    PRIMARY_NAME,
    StudyStages,
    Variant,
    check_variants,
    is_safe_name,
    load_study_stages,
    load_variants,
    primary_only_stages,
    stage_parameter_values,
)

__all__ = [
    "DEFAULT_CHOICES_FILE",
    "Choice",
    "Choices",
    "ChoicesError",
    "check_choices",
    "compare_choices",
    "load_choices",
    "multiverse_grid",
    "parse_choices",
]

DEFAULT_CHOICES_FILE = "_data/10_multiverse/choices.yml"
KINDS = ("branch", "within")


class ChoicesError(ValueError):
    """Raised when the choices file is invalid or does not fit the study."""


@dataclass
class Choice:
    """One analysis choice. ``values`` holds every declared value, selected or not."""

    id: str
    title: str
    kind: str
    stage: str
    parameter: str | None = None
    fixed: str | None = None
    values: list[Any] = dc_field(default_factory=list)
    names: list[str | None] = dc_field(default_factory=list)
    selected: list[bool] = dc_field(default_factory=list)
    primary: int | None = None  # position in ``values``; None for a count
    count: int | None = None

    @property
    def chosen(self) -> list[int]:
        """Positions of the selected values, the primary's first."""
        picked = [i for i, on in enumerate(self.selected) if on]
        return sorted(picked, key=lambda i: i != self.primary)

    @property
    def primary_value(self) -> Any:
        return None if self.primary is None else self.values[self.primary]

    def position(self, value: Any) -> int | None:
        return next((i for i, v in enumerate(self.values) if _same(v, value)), None)


@dataclass
class Product:
    name: str
    choices: list[str]
    results_each: int = 1


@dataclass
class Rule:
    """Combinations that repeat another (``same_as``) or are left out."""

    where: dict[str, int]  # choice id -> position of its value
    reason: str
    product: str | None = None
    same_as: dict[str, int] = dc_field(default_factory=dict)


@dataclass
class Choices:
    choices: list[Choice]
    products: list[Product]
    repeats: list[Rule]
    exclude: list[Rule]
    gather_stage: str | None = None
    gather_complete: str | None = None

    def get(self, choice_id: str) -> Choice:
        return next(c for c in self.choices if c.id == choice_id)

    @property
    def branch_choices(self) -> list[Choice]:
        return [c for c in self.choices if c.kind == "branch"]


# ---------------------------------------------------------------------------
# Reading the file
# ---------------------------------------------------------------------------


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _same(a: Any, b: Any) -> bool:
    """Equality that keeps ``True`` apart from ``1``."""
    return isinstance(a, bool) == isinstance(b, bool) and a == b


def _mapping(raw: Any, what: str, known: set[str], needed: Sequence[str] = ()) -> Mapping[str, Any]:
    if not isinstance(raw, Mapping):
        raise ChoicesError(f"{what} must be a mapping")
    unknown = sorted(str(k) for k in set(raw) - known)
    if unknown:
        raise ChoicesError(f"{what}: unknown keys {', '.join(unknown)}")
    for key in needed:
        if raw.get(key) is None:
            raise ChoicesError(f"{what} needs {key!r}")
    return raw


def _sequence(raw: Any, what: str) -> list[Any]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ChoicesError(f"{what} must be a list")
    return raw


def _text(raw: Any, what: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ChoicesError(f"{what} must be text")
    return raw.strip()


def _positive(raw: Any, what: str) -> int:
    if not isinstance(raw, int) or isinstance(raw, bool) or raw < 1:
        raise ChoicesError(f"{what} must be a whole number of 1 or more")
    return raw


_CHOICE_KEYS = {
    "id", "title", "kind", "stage", "parameter", "fixed", "primary", "values", "count", "allowed",
}


def _parse_choice(raw: Any, number: int) -> Choice:
    raw = _mapping(raw, f"choice {number}", _CHOICE_KEYS, ("id", "kind", "stage"))
    cid = _text(raw["id"], f"choice {number}: id")
    what = f"choice {cid!r}"
    kind = raw["kind"]
    if kind not in KINDS:
        raise ChoicesError(f"{what}: kind must be 'branch' or 'within', not {kind!r}")
    choice = Choice(
        id=cid,
        title=_text(raw.get("title", cid), f"{what}: title"),
        kind=kind,
        stage=_text(raw["stage"], f"{what}: stage"),
    )
    if (raw.get("parameter") is None) == (raw.get("fixed") is None):
        raise ChoicesError(
            f"{what} needs either 'parameter', or 'fixed' with the file that sets it"
        )
    if raw.get("fixed") is not None:
        if kind == "branch":
            raise ChoicesError(f"{what}: a branch choice needs a parameter, so it cannot be fixed")
        choice.fixed = _text(raw["fixed"], f"{what}: fixed")
    else:
        choice.parameter = _text(raw["parameter"], f"{what}: parameter")
    if (raw.get("count") is None) == (raw.get("values") is None):
        raise ChoicesError(f"{what} needs either 'values' or 'count'")
    if raw.get("count") is not None:
        if kind == "branch":
            raise ChoicesError(f"{what}: a branch choice needs 'values', not 'count'")
        for key in ("primary", "allowed"):
            if raw.get(key) is not None:
                raise ChoicesError(f"{what}: {key!r} does not apply to a count")
        choice.count = _positive(raw["count"], f"{what}: count")
        return choice
    _parse_values(choice, raw, what)
    return choice


def _parse_values(choice: Choice, raw: Mapping[str, Any], what: str) -> None:
    allowed = _sequence(raw.get("allowed"), f"{what}: allowed")
    for entry in _sequence(raw["values"], f"{what}: values"):
        entry = _mapping(entry, f"{what}: each value", {"value", "name", "selected", "note"}, ("value",))
        value, name = entry["value"], entry.get("name")
        if choice.kind == "within" and isinstance(value, (list, Mapping)):
            raise ChoicesError(f"{what}: {value!r} must be a single value")
        if choice.position(value) is not None:
            raise ChoicesError(f"{what}: value {value!r} is listed more than once")
        if allowed and not any(_same(value, a) for a in allowed):
            raise ChoicesError(f"{what}: {value!r} is not one of the allowed values")
        if name is not None:
            if choice.kind == "within":
                raise ChoicesError(f"{what}: only values of a branch choice have a 'name'")
            if not isinstance(name, str) or not is_safe_name(name) or name == PRIMARY_NAME:
                raise ChoicesError(
                    f"{what}: name {name!r} must be letters, digits, '.', '_' or '-', start "
                    f"with a letter or digit, and not be {PRIMARY_NAME!r}"
                )
            if name in choice.names:
                raise ChoicesError(f"{what}: name {name!r} is used more than once")
        selected = entry.get("selected", True)
        if not isinstance(selected, bool):
            raise ChoicesError(f"{what}: selected must be true or false")
        if choice.fixed and not selected:
            raise ChoicesError(
                f"{what}: {value!r} cannot be left out, because {choice.fixed} sets the values"
            )
        choice.values.append(value)
        choice.names.append(name)
        choice.selected.append(selected)
    if not choice.values:
        raise ChoicesError(f"{what} needs at least one value")

    if choice.kind == "branch":
        if raw.get("primary") is not None:
            raise ChoicesError(
                f"{what}: the primary value of a branch choice is the one without a 'name'"
            )
        unnamed = [i for i, name in enumerate(choice.names) if name is None]
        if len(unnamed) != 1:
            raise ChoicesError(
                f"{what}: exactly one value, the primary's, has no 'name'; found {len(unnamed)}"
            )
        choice.primary = unnamed[0]
    else:
        if raw.get("primary") is None:
            raise ChoicesError(f"{what} needs 'primary', the value the primary analysis uses")
        choice.primary = choice.position(raw["primary"])
        if choice.primary is None:
            raise ChoicesError(f"{what}: primary {raw['primary']!r} is not one of its values")
    if choice.primary not in choice.chosen:
        raise ChoicesError(
            f"{what}: {choice.primary_value!r} is the primary value and must be selected"
        )


def _parse_where(
    raw: Any, what: str, by_id: Mapping[str, Choice], within: Sequence[str] | None
) -> dict[str, int]:
    if not isinstance(raw, Mapping) or not raw:
        raise ChoicesError(f"{what} must map choices to values")
    out: dict[str, int] = {}
    for cid, value in raw.items():
        if cid not in by_id:
            raise ChoicesError(f"{what}: unknown choice {cid!r}")
        if within is not None and cid not in within:
            raise ChoicesError(f"{what}: choice {cid!r} is not in that product")
        choice = by_id[cid]
        if choice.count is not None:
            raise ChoicesError(f"{what}: {cid!r} is a count, so it has no values to name")
        position = choice.position(value)
        if position is None:
            raise ChoicesError(f"{what}: {value!r} is not a value of {cid!r}")
        out[cid] = position
    return out


def _parse_rule(
    raw: Any, what: str, by_id: Mapping[str, Choice], products: Sequence[Product], *, repeat: bool
) -> Rule:
    known = {"product", "where", "reason"} | ({"same_as"} if repeat else set())
    raw = _mapping(raw, what, known, ("where", "reason", *(("product", "same_as") if repeat else ())))
    members = None
    if raw.get("product") is not None:
        product = next((p for p in products if p.name == raw["product"]), None)
        if product is None:
            raise ChoicesError(f"{what}: unknown product {raw['product']!r}")
        members = product.choices
    rule = Rule(
        where=_parse_where(raw["where"], f"{what}: where", by_id, members),
        reason=_text(raw["reason"], f"{what}: reason"),
        product=raw.get("product"),
    )
    if not repeat:
        if members is None and not any(
            set(rule.where) <= set(p.choices) for p in products
        ) and any(by_id[cid].kind != "branch" for cid in rule.where):
            raise ChoicesError(f"{what}: no product has all of {', '.join(rule.where)}")
    else:
        rule.same_as = _parse_where(raw["same_as"], f"{what}: same_as", by_id, members)
        if any(by_id[cid].kind == "branch" for cid in {*rule.where, *rule.same_as}):
            raise ChoicesError(f"{what}: only 'within' choices can repeat a result")
        if not set(rule.same_as) <= set(rule.where) or not any(
            rule.where[cid] != i for cid, i in rule.same_as.items()
        ):
            raise ChoicesError(
                f"{what}: same_as must give another value for a choice named in 'where'"
            )
    if all(by_id[cid].primary == i for cid, i in rule.where.items()):
        raise ChoicesError(
            f"{what}: this includes the primary combination, which "
            + ("cannot be a repeat; swap where and same_as" if repeat else "cannot be left out")
        )
    return rule


def _unique(names: Sequence[str], what: str) -> None:
    for name in names:
        if names.count(name) > 1:
            raise ChoicesError(f"{what} {name!r} is declared more than once")


def parse_choices(data: Any) -> Choices:
    """Read the contents of a choices file; raise :class:`ChoicesError` for a mistake."""
    data = _mapping(
        data, "the choices file", {"gather", "choices", "products", "repeats", "exclude"}, ("choices",)
    )
    choices = [
        _parse_choice(raw, n) for n, raw in enumerate(_sequence(data["choices"], "choices"), 1)
    ]
    if not choices:
        raise ChoicesError("choices must list at least one choice")
    _unique([c.id for c in choices], "choice")
    _unique([f"{c.stage}: {c.parameter}" for c in choices if c.parameter], "parameter")
    by_id = {c.id: c for c in choices}

    products: list[Product] = []
    raw_products = data.get("products")
    if raw_products is None:
        products.append(Product("all", list(by_id)))
    else:
        if not isinstance(raw_products, Mapping) or not raw_products:
            raise ChoicesError("products must map each name to its choices")
        for name, raw in raw_products.items():
            what = f"product {name!r}"
            name = _text(name, f"{what}: name")
            raw = _mapping(raw, what, {"choices", "results_each"}, ("choices",))
            members = [_text(c, f"{what}: each choice") for c in _sequence(raw["choices"], f"{what}: choices")]
            unknown = [c for c in members if c not in by_id]
            if unknown or not members:
                raise ChoicesError(
                    f"{what}: unknown choices {', '.join(unknown)}" if unknown
                    else f"{what} needs at least one choice"
                )
            _unique(members, f"{what}: choice")
            products.append(
                Product(name, members, _positive(raw.get("results_each", 1), f"{what}: results_each"))
            )

    out = Choices(
        choices=choices,
        products=products,
        repeats=[
            _parse_rule(raw, f"repeat {n}", by_id, products, repeat=True)
            for n, raw in enumerate(_sequence(data.get("repeats"), "repeats"), 1)
        ],
        exclude=[
            _parse_rule(raw, f"exclusion {n}", by_id, products, repeat=False)
            for n, raw in enumerate(_sequence(data.get("exclude"), "exclude"), 1)
        ],
    )
    if data.get("gather") is not None:
        gather = _mapping(data["gather"], "gather", {"stage", "complete"}, ("stage", "complete"))
        out.gather_stage = _text(gather["stage"], "gather: stage")
        out.gather_complete = _text(gather["complete"], "gather: complete")
    return out


def load_choices(
    study_root: str | Path, path: str | Path = DEFAULT_CHOICES_FILE
) -> Choices | None:
    """Read the study's choices file; ``None`` when it has none."""
    file = Path(study_root).expanduser() / path
    if not file.is_file():
        return None
    try:
        return parse_choices(yaml.safe_load(file.read_text(encoding="utf-8")))
    except (yaml.YAMLError, ChoicesError) as exc:
        raise ChoicesError(f"{file}: {exc}") from exc


# ---------------------------------------------------------------------------
# The grid
# ---------------------------------------------------------------------------


def _matches(where: Mapping[str, int], combination: Mapping[str, int]) -> bool:
    return all(combination.get(cid) == i for cid, i in where.items())


def _combinations(choices: Sequence[Choice]) -> Iterator[dict[str, int]]:
    """Every combination of the selected values, the primary's first."""
    ids = [c.id for c in choices]
    for picked in itertools.product(*(c.chosen for c in choices)):
        yield dict(zip(ids, picked))


def _branches(ch: Choices) -> list[dict[str, int]]:
    """The branches' values, without those an exclusion covers for every product."""
    branch_ids = {c.id for c in ch.branch_choices}
    rules = [r.where for r in ch.exclude if r.product is None and set(r.where) <= branch_ids]
    return [b for b in _combinations(ch.branch_choices) if not any(_matches(w, b) for w in rules)]


def _is_repeat(combination: dict[str, int], repeats: Sequence[Rule], ch: Choices) -> bool:
    """Whether another selected combination gives the same result."""
    seen = [combination]
    while True:
        for rule in repeats:
            twin = {**seen[-1], **rule.same_as}
            if _matches(rule.where, seen[-1]) and all(
                ch.get(cid).selected[i] for cid, i in rule.same_as.items()
            ):
                break
        else:
            return len(seen) > 1
        if twin in seen:
            raise ChoicesError(f"product {rule.product!r}: its repeats refer to each other in a circle")
        seen.append(twin)


def _product_size(ch: Choices, product: Product, branches: Sequence[dict[str, int]]) -> dict[str, Any]:
    members = [ch.get(cid) for cid in product.choices]
    branch_ids = [c.id for c in members if c.kind == "branch"]
    repeats = [r for r in ch.repeats if r.product == product.name]
    exclude = [
        r.where for r in ch.exclude
        if r.product == product.name or (r.product is None and set(r.where) <= set(product.choices))
    ]
    # Only the choices that a rule names need working through one by one.
    named = {cid for r in repeats for cid in r.where} | {cid for w in exclude for cid in w}
    within = [c for c in members if c.kind == "within"]
    listed = [c for c in within if c.id in named]
    others = math.prod(c.count or len(c.chosen) for c in within if c.id not in named)

    each = list(_combinations(listed))
    kept = [c for c in each if not _is_repeat(c, repeats, ch)]
    # A product may leave out a branch choice, which then does not divide it.
    groups = [dict(key) for key in dict.fromkeys(tuple((i, b[i]) for i in branch_ids) for b in branches)]
    left_out = sum(any(_matches(w, {**g, **c}) for w in exclude) for g in groups for c in kept)
    per_branch = len(kept) * others
    total = len(groups) * per_branch - left_out * others
    return {
        "choices": list(product.choices),
        "combinations": total,
        "results": total * product.results_each,
        "per_branch": {"combinations": per_branch, "results": per_branch * product.results_each},
        "repeats": len(groups) * (len(each) - len(kept)) * others,
        "left_out": left_out * others,
    }


def _named(ch: Choices, where: Mapping[str, int]) -> dict[str, Any]:
    return {cid: ch.get(cid).values[i] for cid, i in where.items()}


def _as_choices(choices: Choices | Mapping[str, Any]) -> Choices:
    return choices if isinstance(choices, Choices) else parse_choices(choices)


def multiverse_grid(choices: Choices | Mapping[str, Any]) -> dict[str, Any]:
    """The branches, selected values and size of each product.

    *choices* is the contents of a choices file. Nothing else is read, so the
    result does not depend on the state of a study. Returns:

    - ``branches``: ``{name, values, set}`` for each, the primary first. ``set``
      holds the parameters that differ from the primary's, as in ``variants.yml``
    - ``selected``: the selected values of each choice, or its count
    - ``products``: for each, the ``combinations`` and ``results`` over all
      branches, without repeats and exclusions; the same ``per_branch``, where
      exclusions are not subtracted because the stage still calculates them; and
      how many ``repeats`` and ``left_out`` combinations were not counted
    - ``excluded``: each exclusion, with its reason
    """
    ch = _as_choices(choices)
    branches = _branches(ch)
    listed: list[dict[str, Any]] = []
    branch_names: list[str] = []
    for branch in branches:
        names: list[str] = []
        changes: dict[str, dict[str, Any]] = {}
        for choice in ch.branch_choices:
            i = branch[choice.id]
            if i != choice.primary:
                names.append(choice.names[i] or "")
                changes.setdefault(choice.stage, {})[str(choice.parameter)] = choice.values[i]
        branch_names.append("_".join(names) or PRIMARY_NAME)
        listed.append({"name": branch_names[-1], "values": _named(ch, branch), "set": changes})
    _unique(branch_names, "branch")
    return {
        "branches": listed,
        "selected": {
            c.id: c.count if c.count is not None else [v for v, on in zip(c.values, c.selected) if on]
            for c in ch.choices
        },
        "products": {p.name: _product_size(ch, p, branches) for p in ch.products},
        "excluded": [
            {"product": r.product, "where": _named(ch, r.where), "reason": r.reason} for r in ch.exclude
        ],
    }


# ---------------------------------------------------------------------------
# Against a study
# ---------------------------------------------------------------------------


def _check_type(what: str, value: Any, current: Any) -> None:
    if _is_number(value) and _is_number(current):
        if isinstance(current, int) and not float(value).is_integer():
            raise ChoicesError(f"{what}: {value!r} is not a whole number, but {current!r} is")
    elif current is not None and type(value) is not type(current):
        raise ChoicesError(
            f"{what}: {value!r} is not the same kind of value as the current {current!r}"
        )


def _stage_list(choice: Choice, current: Any) -> Any:
    """A ``within`` choice's values as the stage's parameter holds them now.

    The parameter may be a count, a list or comma-separated text. Text is
    matched to the declared values, so that ``"0.4"`` is the number 0.4.
    """
    what = f"choice {choice.id!r}: {choice.stage}'s {choice.parameter}"
    if choice.count is not None:
        if not isinstance(current, int) or isinstance(current, bool):
            raise ChoicesError(f"{what} is {current!r}, not a count")
        return current
    if isinstance(current, str):
        parts = [p.strip() for p in current.split(",") if p.strip()]
        return [next((v for v in choice.values if _written_as(v, p)), p) for p in parts]
    if not isinstance(current, list):
        raise ChoicesError(f"{what} is {current!r}, not a list or comma-separated text")
    for value in choice.values if current else ():
        _check_type(f"choice {choice.id!r}", value, current[0])
    return list(current)


def _written_as(value: Any, text: str) -> bool:
    if _is_number(value):
        try:
            return float(text) == value
        except ValueError:
            return False
    return str(value).lower() == text.lower() if isinstance(value, bool) else value == text


def check_choices(stages: StudyStages, choices: Choices) -> None:
    """Raise :class:`ChoicesError` where *choices* name something the study lacks.

    The primary values must also be the ones the study's parameters hold now.
    Other differences are not errors; :func:`compare_choices` reports them.
    """
    primary_only = primary_only_stages(stages)
    for choice in choices.choices:
        what = f"choice {choice.id!r}"
        if choice.stage not in stages.metas:
            raise ChoicesError(
                f"{what}: unknown stage {choice.stage!r}; known stages: {', '.join(stages.order)}"
            )
        if choice.fixed:
            if not (stages.root / choice.fixed).is_file():
                raise ChoicesError(f"{what}: {choice.fixed} does not exist")
            continue
        if choice.kind == "branch" and choice.stage in primary_only:
            raise ChoicesError(f"{what}: branches do not run stage {choice.stage!r}")
        current = _parameter(stages, choice)
        if choice.kind == "within":
            _stage_list(choice, current)
            continue
        for value in choice.values:
            _check_type(what, value, current)
        primary = choice.primary_value
        if not _same(primary, current):
            raise ChoicesError(
                f"{what}: {primary!r} is the value without a name, but the primary run uses "
                f"{current!r} ({choice.stage}'s {choice.parameter})"
            )
    if choices.gather_stage is not None:
        if choices.gather_stage not in stages.metas:
            raise ChoicesError(f"gather: unknown stage {choices.gather_stage!r}")
        output = (stages.metas[choices.gather_stage].get("meta") or {}).get("output")
        columns = output.get("columns") if isinstance(output, Mapping) else None
        if columns and choices.gather_complete not in columns:
            raise ChoicesError(
                f"gather: {choices.gather_stage} does not save a field {choices.gather_complete!r}"
            )


def _parameter(stages: StudyStages, choice: Choice) -> Any:
    values = stage_parameter_values(stages.metas[choice.stage])
    if values is None or choice.parameter not in values:
        raise ChoicesError(
            f"choice {choice.id!r}: {choice.stage} has no parameter {choice.parameter!r}"
        )
    return values[choice.parameter]


def _new_settings(stages: StudyStages, changes: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """*changes* without the values the primary run already has."""
    out = {}
    for sid, params in changes.items():
        current = stage_parameter_values(stages.metas[sid]) or {}
        kept = {k: v for k, v in params.items() if k not in current or not _same(v, current[k])}
        if kept:
            out[sid] = kept
    return out


def compare_choices(
    study_root: str | Path,
    *,
    choices_file: str | Path = DEFAULT_CHOICES_FILE,
    variants_file: str | Path = DEFAULT_VARIANTS_FILE,
) -> dict[str, Any]:
    """The study's grid, and where its other files differ from ``choices.yml``.

    Returns the contents of :func:`multiverse_grid` with ``differences``, a list of
    ``{kind, text, ...}``, and ``agrees``, true when there are none. Kinds are
    ``branch_not_declared``, ``branch_not_chosen``, ``branch_settings``,
    ``branch_name`` and ``values``. Reads the study and changes nothing.
    """
    choices = load_choices(study_root, choices_file)
    if choices is None:
        raise ChoicesError(f"{os.path.join(study_root, choices_file)} does not exist")
    stages = load_study_stages(study_root)
    check_choices(stages, choices)
    grid = multiverse_grid(choices)
    chosen = {b["name"]: b["set"] for b in grid["branches"] if b["name"] != PRIMARY_NAME}
    check_variants(stages, [Variant(name=n, set=s) for n, s in chosen.items()])
    variants = load_variants(study_root, variants_file)
    check_variants(stages, variants)
    declared = {v.name: _new_settings(stages, v.set) for v in variants}

    found: list[dict[str, Any]] = []
    unmatched = {n: s for n, s in declared.items() if n not in chosen}
    for name, settings in chosen.items():
        if name in declared:
            if declared[name] != settings:
                found.append({
                    "kind": "branch_settings", "branch": name,
                    "text": f"{name} has other settings in {variants_file}",
                    "chosen": settings, "declared": declared[name],
                })
            continue
        other = next((n for n, s in unmatched.items() if s == settings), None)
        if other is not None:
            del unmatched[other]
            found.append({
                "kind": "branch_name", "branch": name, "declared": other,
                "text": f"{name} is called {other} in {variants_file}",
            })
        else:
            found.append({
                "kind": "branch_not_declared", "branch": name,
                "text": f"{name} is chosen but is not in {variants_file}",
            })
    found += [
        {"kind": "branch_not_chosen", "branch": n,
         "text": f"{n} is in {variants_file} but is not chosen"}
        for n in unmatched
    ]
    for choice in choices.choices:
        if choice.kind != "within" or choice.fixed:
            continue
        now = _stage_list(choice, _parameter(stages, choice))
        want = grid["selected"][choice.id]
        if choice.count is None:
            same = len(now) == len(want) and all(any(_same(a, b) for b in now) for a in want)
        else:
            same = now == want
        if not same:
            found.append({
                "kind": "values", "choice": choice.id, "chosen": want, "declared": now,
                "text": f"{choice.stage}'s {choice.parameter} is {_show(now)}, not {_show(want)}",
            })
    return {**grid, "agrees": not found, "differences": found}


def _show(values: Any) -> str:
    return ", ".join(map(str, values)) if isinstance(values, list) else str(values)
