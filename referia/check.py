"""Config-file linting for referia.

``scan_configs(root)`` walks a directory tree, attempts to ``yaml.safe_load``
every ``_referia.yml`` it finds, and returns a structured list of results.

Each result dict has the keys::

    path           – absolute path to the file
    relative_path  – path relative to the root
    ok             – True if YAML parsed without error
    error          – YAML error message (None if ok)
    line           – 1-indexed line number of the error (None if ok)
    column         – 1-indexed column number of the error (None if ok)
    category       – short error category string (None if ok)
    context        – list of annotated source lines around the error
    suggested_fix  – human-readable hint (None if ok or unknown)
    dialect        – DialectReport fields (None if parse failed)
    warnings       – list of messages that do not make the config invalid

Use ``format_text`` / ``format_json`` to render the result set for display or
LLM consumption.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from referia.config.compute_rules import compute_warnings
from referia.config.dialect import (
    SUPPORTED_CONFIG_VERSION,
    detect_config_dialect,
    get_version_enforcement,
)
from referia.config.files import iter_configs


# ---------------------------------------------------------------------------
# Error categorisation
# ---------------------------------------------------------------------------

_CATEGORIES: list[tuple[str, str, str]] = [
    # (substring in error message, category slug, suggested fix template)
    (
        "while scanning an alias",
        "unquoted_glob_star",
        (
            "A bare '*' or '*...' is interpreted as a YAML alias.  "
            "Quote the value in double quotes.  "
            "Example:  glob: \"*\"  or  glob: \"*_foo.pdf\""
        ),
    ),
    (
        "while scanning a double-quoted scalar",
        "invalid_escape_in_double_quotes",
        (
            "A backslash sequence in a double-quoted string is invalid YAML "
            "(e.g. '\\(' is not a recognised escape).  "
            "Switch the string to single quotes or escape the backslash as '\\\\\\\\'."
        ),
    ),
    (
        "while scanning a simple key",
        "unquoted_colon_or_special_char",
        (
            "A value contains an unquoted ':' or other special character, or "
            "a simple key spans multiple lines.  "
            "Quote the value in single or double quotes."
        ),
    ),
    (
        "mapping values are not allowed here",
        "inline_value_with_subkeys",
        (
            "A key has both an inline scalar value and sub-keys (mapping "
            "values cannot follow the scalar).  "
            "Remove the inline value, or quote the value if ':' appears inside it.  "
            "Example: change  `index: Name: \\n  key: val`  to  `index: \"Name: \"`"
        ),
    ),
    (
        "while parsing a block mapping",
        "indentation_error",
        (
            "A block mapping has inconsistent indentation.  "
            "Ensure all sibling keys are indented by the same number of spaces."
        ),
    ),
]


def _categorize_error(error_msg: str) -> tuple[str, str | None]:
    """Return ``(category_slug, suggested_fix)`` for a YAML error message."""
    lower = error_msg.lower()
    for needle, slug, fix in _CATEGORIES:
        if needle in lower:
            return slug, fix
    return "unknown", None


def _collect_populate_button_fields_from_entries(entries: Any, out: set[str]) -> None:
    """Recursively collect ``PopulateButton`` ``field`` names from review specs."""
    if isinstance(entries, dict):
        if entries.get("type") == "PopulateButton":
            field = entries.get("field")
            if isinstance(field, str) and field.strip():
                out.add(field.strip())
        for child_key in ("entries", "children", "body"):
            if child_key in entries:
                _collect_populate_button_fields_from_entries(
                    entries[child_key], out
                )
    elif isinstance(entries, list):
        for item in entries:
            _collect_populate_button_fields_from_entries(item, out)


def _stage_populate_button_fields(
    data: dict[str, Any], yml_path: Path
) -> set[str]:
    """Return all ``PopulateButton`` field names declared in *data*'s ``review``.

    Expands templates and review clusters via ``Interface`` (without loading
    inherited parents or data stores), falling back to walking raw ``review``
    entries if template/cluster expansion fails on partial configs.
    """
    import copy

    found: set[str] = set()
    _collect_populate_button_fields_from_entries(data.get("review"), found)
    if "review" not in data:
        return found
    try:
        from referia.config.interface import Interface

        isolated = copy.deepcopy(data)
        isolated.pop("inherit", None)
        iface = Interface(
            data=isolated,
            directory=str(yml_path.parent),
            user_file=yml_path.name,
            unbounded_paths=True,
        )
        expanded_review = iface._data.get("review")
        _collect_populate_button_fields_from_entries(expanded_review, found)
    except Exception:
        pass
    return found


def _find_top_level_key_context(
    content: str, key: str
) -> tuple[int | None, list[str]]:
    """Locate ``^key:`` in *content* and return ``(1_indexed_line, context_lines)``."""
    import re

    lines = content.splitlines()
    pattern = re.compile(rf"^{re.escape(key)}\s*:")
    line_idx: int | None = None
    for idx, text in enumerate(lines):
        if pattern.match(text):
            line_idx = idx
            break
    if line_idx is None:
        return None, []
    start = max(0, line_idx - 3)
    end = min(len(lines), line_idx + 4)
    context = [
        f"{'→' if i == line_idx else ' '} {i + 1:4d} | {lines[i]}"
        for i in range(start, end)
    ]
    return line_idx + 1, context


def _validate_execute_declaration(
    data: dict[str, Any],
    yml_path: Path,
    content: str,
    base: dict[str, Any],
) -> None:
    """Validate ``execute:`` list against this stage's ``PopulateButton`` fields (CIP-002D)."""
    if "execute" not in data:
        return
    raw_execute = data["execute"]
    line_no, context = _find_top_level_key_context(content, "execute")

    if not isinstance(raw_execute, list):
        base["ok"] = False
        base["line"] = line_no
        base["context"] = context
        base["category"] = "invalid_execute"
        base["error"] = (
            f"'execute' must be a list of PopulateButton field names, "
            f"got {type(raw_execute).__name__}"
        )
        base["suggested_fix"] = (
            "Write `execute:` as a YAML list of PopulateButton field names, "
            "for example `execute: [_embed]`."
        )
        return

    cleaned: list[str] = []
    for item in raw_execute:
        if not isinstance(item, str) or not item.strip():
            base["ok"] = False
            base["line"] = line_no
            base["context"] = context
            base["category"] = "invalid_execute"
            base["error"] = (
                f"'execute' entries must be non-empty strings, got {item!r}"
            )
            base["suggested_fix"] = (
                "Ensure every entry under `execute:` is a non-empty string "
                "naming a `PopulateButton` `field`."
            )
            return
        cleaned.append(item.strip())

    if not cleaned:
        return

    button_fields = _stage_populate_button_fields(data, yml_path)
    missing = [name for name in cleaned if name not in button_fields]
    if missing:
        available = sorted(button_fields)
        avail_hint = (
            f" Available PopulateButton fields: {', '.join(available)}."
            if available
            else " This stage declares no PopulateButton widgets in `review:`."
        )
        base["ok"] = False
        base["line"] = line_no
        base["context"] = context
        base["category"] = "unknown_execute_button"
        base["error"] = (
            "execute references unknown PopulateButton field(s): "
            + ", ".join(missing)
        )
        base["suggested_fix"] = (
            "Match each `execute:` entry to a `type: PopulateButton` `field:` "
            "in this stage's `review:` section." + avail_hint
        )


def _set_check_error(
    base: dict[str, Any], line_no, context, category: str, error: str, fix: str
) -> None:
    base["ok"] = False
    base["line"] = line_no
    base["context"] = context
    base["category"] = category
    base["error"] = error
    base["suggested_fix"] = fix


def _validate_checks_declaration(
    data: dict[str, Any],
    yml_path: Path,
    content: str,
    base: dict[str, Any],
) -> None:
    """Validate a stage's ``checks:`` list (CIP-0030 Part 3).

    Reports bad specs (unknown measures, duplicate names, missing limits),
    stores the stage does not declare, and, when the store is on disk,
    columns it lacks.
    """
    import os

    from referia.assess.compute.pipeline import (
        READ_STORE_ROLES,
        WRITE_STORE_ROLES,
        _iter_role_stores,
    )
    from referia.assess.stage_checks import (
        CheckSpecError,
        check_columns,
        expected_count,
        parse_checks,
        read_check_store,
        store_path,
    )

    if "checks" not in data:
        return
    line_no, context = _find_top_level_key_context(content, "checks")
    try:
        checks = parse_checks(data["checks"])
    except CheckSpecError as exc:
        _set_check_error(
            base, line_no, context, "invalid_checks", f"checks: {exc}",
            "Give each check a unique name, a store, a measure (rows, missing, "
            "distinct, min, max, value or items; all but rows need a column) and at "
            "least one of expect, expect_from, min, max or max_change.",
        )
        return

    declared = {
        os.path.normpath(key): key
        for _role, key in _iter_role_stores(data, READ_STORE_ROLES | WRITE_STORE_ROLES)
    }
    for check in checks:
        if os.path.normpath(check.store) not in declared:
            known = ", ".join(sorted(declared.values())) or "none"
            _set_check_error(
                base, line_no, context, "unknown_check_store",
                f"check {check.name!r} measures {check.store!r}, which this stage does not declare",
                f"Name one of this stage's stores (declared: {known}).",
            )
            return
        try:
            expected_count(check, yml_path.parent)
        except ValueError as exc:
            _set_check_error(
                base, line_no, context, "unknown_check_count",
                f"check {check.name!r}: {exc}",
                "Name the study's choices file and one of its products, or use expect.",
            )
            return
        path = store_path(yml_path.parent, check.store)
        if not path.is_file():
            continue
        try:
            df = read_check_store(path)
        except Exception as exc:
            base["warnings"].append(f"check {check.name!r}: could not read {check.store}: {exc}")
            continue
        missing = [c for c in check_columns(check) if c not in df.columns]
        if missing:
            _set_check_error(
                base, line_no, context, "unknown_check_column",
                f"check {check.name!r}: {check.store} has no column(s) {', '.join(missing)}",
                "Columns in the store: " + ", ".join(map(str, df.columns)) + ".",
            )
            return


def _add_compute_warnings(data: dict[str, Any], base: dict[str, Any]) -> None:
    """Warn about computes that are in the wrong place (CIP-0044)."""
    try:
        base["warnings"].extend(compute_warnings(data))
    except Exception as exc:
        base["warnings"].append(f"could not check the computes: {exc}")


def _add_localpdf_warnings(data: dict[str, Any], base: dict[str, Any]) -> None:
    """Warn about ``localpdf`` entries with a fixed file that is not a PDF (CIP-0047).

    A file that comes from a field differs between records, so it is checked
    when the page is shown.
    """
    from referia.util.file_types import is_pdf_name

    section = data.get("localpdf")
    for n, view in enumerate(section if isinstance(section, list) else [section]):
        name = view.get("file") if isinstance(view, dict) else None
        if isinstance(name, str) and name and not is_pdf_name(name):
            base["warnings"].append(
                f"localpdf[{n}] names {name!r}, which is not a PDF: use localfile for it, "
                "because localpdf will stop showing it in a later release"
            )


# ---------------------------------------------------------------------------
# Single-file checker
# ---------------------------------------------------------------------------

def _check_one(
    yml_path: Path,
    root_path: Path,
    *,
    version_enforcement: str | None = None,
) -> dict[str, Any]:
    """Check a single ``_referia.yml``.  Always returns a result dict."""
    rel = str(yml_path.relative_to(root_path))
    base: dict[str, Any] = {
        "path": str(yml_path),
        "relative_path": rel,
        "ok": True,
        "error": None,
        "line": None,
        "column": None,
        "category": None,
        "context": [],
        "suggested_fix": None,
        "dialect": None,
        "warnings": [],
    }
    mode = version_enforcement or get_version_enforcement()
    try:
        from referia.config.files import read_config_mapping

        content = yml_path.read_text(encoding="utf-8")
        data = read_config_mapping(yml_path)
        if data is None:
            data = {}
        if isinstance(data, dict):
            report = detect_config_dialect(data)
            base["dialect"] = report.as_dict()
            if report.conflicts:
                base["ok"] = False
                base["error"] = (
                    "dialect conflict: " + ", ".join(report.conflicts)
                )
                base["category"] = "dialect_conflict"
                base["suggested_fix"] = (
                    "Remove mixed v1/v2 keys that name the same slot "
                    "(e.g. allocation with input, scores with output)."
                )
            declared = report.version_declared
            if (
                declared is not None
                and declared > SUPPORTED_CONFIG_VERSION
            ):
                base["ok"] = False
                base["error"] = (
                    f"referia_config_version={declared} is newer than "
                    f"supported {SUPPORTED_CONFIG_VERSION}"
                )
                base["category"] = "unsupported_config_version"
                base["suggested_fix"] = (
                    "Upgrade referia or lower referia_config_version."
                )
            elif declared is None and report.version_inferred != 0:
                msg = (
                    "missing referia_config_version; "
                    "run `referia migrate --root DIR --stamp-only --write`"
                )
                if mode == "error":
                    base["ok"] = False
                    base["error"] = msg
                    base["category"] = "missing_config_version"
                    base["suggested_fix"] = (
                        "Add referia_config_version: 1 or 2, or stamp "
                        "with referia migrate --stamp-only --write."
                    )
                elif mode == "warn":
                    base["warnings"].append(msg)
            if base["ok"]:
                _validate_execute_declaration(data, yml_path, content, base)
            if base["ok"]:
                _validate_checks_declaration(data, yml_path, content, base)
            _add_compute_warnings(data, base)
            _add_localpdf_warnings(data, base)
        else:
            base["dialect"] = {
                "version_declared": None,
                "version_inferred": None,
                "markers": [],
                "conflicts": [],
                "needs_normalise": False,
                "notes": ["YAML root is not a mapping"],
            }
        return base
    except Exception as exc:
        try:
            content  # noqa: B018 — ensure it is bound even on open() failure
        except NameError:
            content = ""

        lines = content.splitlines()
        line_no: int | None = None
        col_no: int | None = None
        try:
            mark = exc.problem_mark  # type: ignore[attr-defined]
            line_no = mark.line      # 0-indexed
            col_no = mark.column     # 0-indexed
        except AttributeError:
            pass

        context: list[str] = []
        if line_no is not None:
            start = max(0, line_no - 3)
            end = min(len(lines), line_no + 4)
            for i in range(start, end):
                marker = "→" if i == line_no else " "
                context.append(f"{marker} {i + 1:4d} | {lines[i]}")

        error_msg = str(exc)
        category, suggested_fix = _categorize_error(error_msg)

        return {
            **base,
            "ok": False,
            "error": error_msg,
            "line": line_no + 1 if line_no is not None else None,
            "column": col_no + 1 if col_no is not None else None,
            "category": category,
            "context": context,
            "suggested_fix": suggested_fix,
        }


# ---------------------------------------------------------------------------
# Root scanner
# ---------------------------------------------------------------------------

def scan_configs(
    root: str,
    *,
    version_enforcement: str | None = None,
) -> list[dict[str, Any]]:
    """Scan all ``_referia.yml`` files under *root* and return results.

    Results are sorted by ``relative_path``.  Each entry is a dict as
    described in the module docstring.
    """
    root_path = Path(root).expanduser().resolve()
    results = []
    from referia.config.permalinks import (
        URL_MODE_PERMALINK,
        is_permalink_config,
        iter_markdown_under,
        resolve_url_mode,
        site_exclude_patterns,
    )
    from referia.config.files import read_config_mapping
    from referia.config.site import _read_mapping, find_site_config

    if resolve_url_mode(root_path) == URL_MODE_PERMALINK:
        found = find_site_config(root_path, stop=root_path)
        exclude = site_exclude_patterns(_read_mapping(found) if found else {})
        for md in iter_markdown_under(root_path, exclude):
            try:
                mapping = read_config_mapping(md)
            except Exception:
                mapping = {}
            if not isinstance(mapping, dict):
                mapping = {}
            layout = str(mapping.get("layout") or "").strip()
            if layout != "referia" and mapping.get("referia_config_version") is None:
                continue
            results.append(
                _check_one(
                    md, root_path, version_enforcement=version_enforcement
                )
            )
            if layout == "referia" and not is_permalink_config(mapping):
                last = results[-1]
                if last.get("ok"):
                    last["ok"] = False
                    last["error"] = (
                        "layout: referia without referia_config_version "
                        "and permalink"
                    )
                    last["category"] = "missing_permalink"
                    last["suggested_fix"] = (
                        "Add permalink: /page/ and referia_config_version "
                        "to this page, or drop layout: referia."
                    )
        return results

    for yml in iter_configs(root_path):
        results.append(
            _check_one(
                yml, root_path, version_enforcement=version_enforcement
            )
        )
    return results


# ---------------------------------------------------------------------------
# Formatters
# ---------------------------------------------------------------------------

def _dialect_bucket(result: dict[str, Any]) -> str:
    """Classify a successful parse into a dialect summary bucket."""
    d = result.get("dialect") or {}
    inferred = d.get("version_inferred")
    declared = d.get("version_declared")
    if inferred == 0:
        return "v0"
    if d.get("conflicts"):
        return "mixed"
    if inferred == 1:
        return "v1_stamped" if declared is not None else "v1_unlabelled"
    if inferred == 2:
        return "v2_stamped" if declared is not None else "v2_unlabelled"
    return "unknown"


def format_text(results: list[dict[str, Any]], root: str) -> str:
    """Return a human-readable report string."""
    lines: list[str] = []
    root_abs = str(Path(root).expanduser().resolve())
    total = len(results)
    errors = [r for r in results if not r["ok"]]
    ok_count = total - len(errors)

    buckets = {
        "v0": 0,
        "v1_unlabelled": 0,
        "v1_stamped": 0,
        "v2_unlabelled": 0,
        "v2_stamped": 0,
        "mixed": 0,
        "parse_error": 0,
        "unknown": 0,
    }
    for r in results:
        if not r["ok"] and r.get("category") != "dialect_conflict":
            buckets["parse_error"] += 1
        else:
            buckets[_dialect_bucket(r)] += 1

    lines.append(f"Scanning {root_abs} ...")
    lines.append(f"  {total} config(s) found")
    lines.append("")
    lines.append(f"  \u2713 {ok_count:>4}  OK")
    lines.append(f"  \u2717 {len(errors):>4}  error(s)")
    warn_count = sum(len(r.get("warnings") or []) for r in results)
    lines.append(f"  ! {warn_count:>4}  warning(s)")
    lines.append("")
    lines.append("  Dialect:")
    lines.append(f"    v0              {buckets['v0']:>4}")
    lines.append(f"    v1 unlabelled   {buckets['v1_unlabelled']:>4}")
    lines.append(f"    v1 stamped      {buckets['v1_stamped']:>4}")
    lines.append(f"    v2 unlabelled   {buckets['v2_unlabelled']:>4}")
    lines.append(f"    v2 stamped      {buckets['v2_stamped']:>4}")
    lines.append(f"    mixed           {buckets['mixed']:>4}")
    lines.append(f"    parse error     {buckets['parse_error']:>4}")

    warned = [r for r in results if r.get("warnings")]
    if warned:
        lines.append("")
        lines.append("Warnings:")
        for r in warned:
            for w in r["warnings"]:
                lines.append(f"  ! {r['relative_path']}: {w}")

    if not errors:
        lines.append("")
        lines.append("All configs are valid.")
        return "\n".join(lines)

    lines.append("")
    for r in errors:
        sep = "\u2500" * 60
        header = f"\u2514\u2500 {r['relative_path']}"
        if r["line"] is not None:
            header += f"  (line {r['line']})"
        lines.append(header)
        lines.append(f"   Category : {r['category']}")
        # Show first line of error message only to keep output concise
        first_line = r["error"].splitlines()[0] if r["error"] else ""
        lines.append(f"   Error    : {first_line}")
        if r["context"]:
            lines.append("   Context  :")
            for ctx_line in r["context"]:
                lines.append(f"     {ctx_line}")
        if r["suggested_fix"]:
            # Word-wrap the fix hint at 70 chars
            import textwrap
            fix_lines = textwrap.wrap(r["suggested_fix"], width=70)
            lines.append(f"   Fix      : {fix_lines[0]}")
            for fl in fix_lines[1:]:
                lines.append(f"              {fl}")
        lines.append("")

    return "\n".join(lines)


def format_json(results: list[dict[str, Any]], root: str) -> str:
    """Return a JSON report string suitable for LLM consumption."""
    root_abs = str(Path(root).expanduser().resolve())
    errors = [r for r in results if not r["ok"]]
    warnings = [
        {"path": r["path"], "relative_path": r["relative_path"], "warning": w}
        for r in results
        for w in (r.get("warnings") or [])
    ]
    payload = {
        "root": root_abs,
        "total_scanned": len(results),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors,
        "warnings": warnings,
        "results": results,
    }
    return json.dumps(payload, indent=2)
