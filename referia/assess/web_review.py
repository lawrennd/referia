"""Stateful review session for the referia web display backend.

``WebReviewer`` wraps ``Interface`` and ``CustomDataFrame`` to provide the same
core review semantics as ``Reviewer`` without any ipywidgets dependency.  It is
the data/logic layer consumed by the FastAPI routes in ``referia.web.app``.

Public API
----------
WebReviewer(user_file, directory)
    Construct from a ``_referia.yml`` configuration file.

web_reviewer.index_list() -> list
    All valid record indices.

web_reviewer.get_index() -> object
    The currently active record index.

web_reviewer.set_index(index)
    Switch to a different record.

web_reviewer.get_value(column) -> object
    Current data value for *column* in the active record.

web_reviewer.set_value(column, value)
    Update *column* for the active record and trigger on-change logic
    (timestamps, combinators).

web_reviewer.save_flows()
    Persist data to output files.

web_reviewer.load_flows(reload=False)
    Reload data from source files.

web_reviewer.get_widget_specs() -> list[dict]
    Flat, ordered list of widget spec dicts derived from ``interface["review"]``
    and ``interface["viewer"]``.

web_reviewer.affected_widgets(column) -> set[str]
    Column names whose displayed values may change after *column* is updated
    (``visible_if`` dependents and combinator widget fields — not the whole form).
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd

from lynguine import log as _lynguine_log
from referia.util import dates

log = logging.getLogger(__name__)

#: Settings that name a file to show as it is (CIP-0047). ``localfile`` takes any
#: type. The last three are older names for the same thing.
LOCAL_FILE_KINDS = ("localpdf", "localfile", "localdocx", "localvideo", "localipynb")

#: Every setting that web pages show as a document, in the order they are listed.
DOCUMENT_KINDS = (
    "localpdf", "editpdf", "redactpdf",
    "localfile", "localdocx", "localvideo", "localipynb",
)

# Widget types that contain nested entries rather than being rendered directly.
_CLUSTER_TYPES = frozenset(
    {"group", "load", "composite", "loop", "precompute", "postcompute", "Section"}
)

# Clusters that stay nested for web form rendering (collapsible sections).
_PRESERVE_CLUSTER_TYPES = frozenset({"Section"})

# Widget types that don't carry a data field (no column to refresh).
_NON_FIELD_TYPES = frozenset(
    {"Label", "HTML", "HTMLMath", "Markdown",
     "SaveButton", "ReloadButton", "PopulateButton", "RunButton"}
)

# referia CIP-0010 display layouts (viewer/review chrome).
_VALID_DISPLAY_LAYOUTS = frozenset({"side_by_side", "inline_list"})
_VALID_LIST_PAGING = frozenset({"append", "page"})
DEFAULT_LIST_PAGE_SIZE = 50

# Relative calendar tokens for ``display.filter_defaults`` date bounds.
_RELATIVE_DATE_RE = re.compile(r"^today(?:([+-])(\d+)d)?$", re.IGNORECASE)

# Lynguine store codecs. A ``documents:`` mapping with these types is a named
# store (filename/directory), not a generate-document action. Misusing that
# reserved key produced a "Create yaml" button whose download 404'd.
_STORE_DOCUMENT_TYPES = frozenset(
    {"yaml", "yml", "csv", "excel", "xlsx", "json", "parquet", "pickle"}
)
_DOCUMENT_ACTION_KEYS = frozenset(
    {"content", "body", "header", "footer", "tally", "display", "liquid", "use", "template"}
)


def _is_document_action(doc: Any) -> bool:
    """True when *doc* is a generate-document spec, not a lynguine store."""
    if not isinstance(doc, dict) or "type" not in doc:
        return False
    dtype = str(doc.get("type") or "").strip().casefold()
    if dtype in _STORE_DOCUMENT_TYPES and "filename" in doc:
        if not any(key in doc for key in _DOCUMENT_ACTION_KEYS):
            return False
    return True


def _pdf_page_count(path) -> int:
    """Number of pages in the PDF at *path*, via pdftk."""
    import pypdftk

    return int(pypdftk.get_num_pages(str(path)))


def _visible_if_depends_on(condition: Any, column: str) -> bool:
    """True when a widget ``visible_if`` condition references *column*."""
    if isinstance(condition, str):
        return condition == column
    if isinstance(condition, dict):
        return str(condition.get("field") or "") == column
    return False


def resolve_relative_date(value: Any, *, today: date | None = None) -> str:
    """Resolve ``today`` / ``today±Nd`` tokens to ISO dates; pass other strings through.

    *today* is by default the date in UTC, as for a run (CIP-0046).
    """
    if value is None:
        return ""
    text = str(value).strip()
    match = _RELATIVE_DATE_RE.match(text)
    if not match:
        return text
    base = today or dates.utc_today()
    sign, amount = match.group(1), match.group(2)
    if sign is None:
        return base.isoformat()
    delta = timedelta(days=int(amount))
    return (base - delta if sign == "-" else base + delta).isoformat()


def resolve_filter_defaults(
    raw: dict[str, Any],
    *,
    today: date | None = None,
    filter_specs: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Normalise ``display.filter_defaults`` for session filter state.

    Booleans become ``\"true\"`` / ``\"false\"``. Nested dicts (e.g. date_range)
    resolve relative date strings on each value. Tristate boolean strings
    (``Any`` / ``True`` / ``False``) and presence strings (``Any`` / ``Filled``
    / ``Empty``) in any capitalisation become lowercase so they match the
    filter bar and ``working_indices``; unknown values on a ``type: presence``
    field fall back to ``\"any\"``.
    """
    types_by_field: dict[str, str] = {}
    for spec in filter_specs or ():
        if isinstance(spec, dict) and spec.get("field"):
            types_by_field[str(spec["field"])] = str(
                spec.get("type") or "categorical"
            )

    out: dict[str, Any] = {}
    for key, value in raw.items():
        name = str(key)
        if types_by_field.get(name) == "presence":
            if isinstance(value, str):
                lowered = value.strip().lower()
                out[name] = (
                    lowered if lowered in {"any", "filled", "empty"} else "any"
                )
            else:
                out[name] = "any"
        elif isinstance(value, dict):
            out[name] = {
                str(sub_key): (
                    resolve_relative_date(sub_val, today=today)
                    if isinstance(sub_val, str)
                    else sub_val
                )
                for sub_key, sub_val in value.items()
            }
        elif isinstance(value, bool):
            out[name] = "true" if value else "false"
        elif isinstance(value, str):
            lowered = value.strip().lower()
            if lowered in {"any", "true", "false", "filled", "empty"}:
                out[name] = lowered
            else:
                out[name] = resolve_relative_date(value, today=today)
        else:
            out[name] = value
    return out


# Identity / link columns the listing paints even when they have no widget.
# Without these, a hub of child configs (Checkbox + Save only) shows the
# index as a dead title and drops ``config_url``.
LISTING_CHROME_FIELDS = frozenset(
    {
        "title",
        "Title",
        "Name",
        "description",
        "Description",
        "filename",
        "date",
        "Date",
        "referia_config_version",
        "version",
        "config_url",
        "configUrl",
        "url",
        "sourceDirectory",
    }
)


def listing_row_fields(reviewer) -> set[str] | None:
    """Columns one painted ``inline_list`` row needs.

    Populate ``row_args`` still read the full frame (nested
    ``extraction_phrases``, source ``text``). Listing HTML must not copy
    those per row — CIP-0020 windows paint, not Access. ``None`` keeps
    today's full-row walk when the review has no field widgets.

    Also walks ``documents`` / ``summary_documents`` action ``visible_if``
    gates (e.g. ``markedFlag`` for Create email buttons).
    """
    wanted: set[str] = set(LISTING_CHROME_FIELDS)

    def _walk(specs) -> None:
        for spec in specs or []:
            if not isinstance(spec, dict):
                continue
            field = spec.get("field")
            if field:
                wanted.add(str(field))
            args = spec.get("args") or {}
            if isinstance(args, dict):
                for key in (
                    "target",
                    "refresh_if",
                    "skip_empty",
                    "requires",
                    "options_field",
                    "options_labels_field",
                ):
                    raw = args.get(key)
                    if raw not in (None, False, ""):
                        wanted.add(str(raw))
            condition = spec.get("visible_if")
            if isinstance(condition, str) and condition:
                wanted.add(condition)
            elif isinstance(condition, dict):
                vif = condition.get("field")
                if vif:
                    wanted.add(str(vif))
            _walk(spec.get("entries"))

    try:
        _walk(reviewer.get_review_specs())
    except Exception:
        return None
    try:
        getter = getattr(reviewer, "get_display_detail_fields", None)
        if callable(getter):
            details = getter()
        else:
            details = [reviewer.get_display_detail_field()]
        for detail in details:
            if isinstance(detail, str) and detail.strip():
                wanted.add(detail.strip())
    except Exception:
        pass
    # Per-row local documents gate on visible_if like review widgets.
    section = getattr(reviewer, "_interface_section", None)
    if callable(section):
        for kind in DOCUMENT_KINDS:
            try:
                views = section(kind)
            except Exception:
                continue
            for view in views or []:
                if not isinstance(view, dict):
                    continue
                condition = view.get("visible_if")
                if isinstance(condition, str) and condition:
                    wanted.add(condition)
                elif isinstance(condition, dict) and condition.get("field"):
                    wanted.add(str(condition["field"]))
    # Document action buttons (Create Word / Create email) live outside review
    # specs; their visible_if fields must still be on each listing row.
    list_docs = getattr(reviewer, "list_document_entries", None)
    if callable(list_docs):
        for section in ("documents", "summary_documents"):
            try:
                _walk(list_docs(section))
            except TypeError:
                if section == "documents":
                    try:
                        _walk(list_docs())
                    except Exception:
                        pass
            except Exception:
                pass
    return wanted or None


_LIQUID_ROWS_RE = re.compile(r"(?:\{\{|\{%)[^}]*\brows\b")


def _liquid_mentions_rows(spec: dict | None) -> bool:
    """True when a viewer template actually uses the Liquid ``rows`` local.

    ``inline_list`` used to call :meth:`WebReviewer.get_rows` for every
    viewer. That walks the full working set × every column — nested
    ``extraction_phrases`` on 07_grounds is ~40s even after CIP-0020
    windows the HTML. English copy such as "50 rows" must not trigger it.
    """
    if not isinstance(spec, dict):
        return False
    for key in ("liquid", "display", "markdown", "html"):
        src = spec.get(key)
        if isinstance(src, str) and _LIQUID_ROWS_RE.search(src):
            return True
    return False


def listing_window(
    working: list,
    *,
    page_size: int = DEFAULT_LIST_PAGE_SIZE,
    offset: int = 0,
    page: int | None = None,
    paging: str = "append",
) -> dict[str, Any]:
    """Slice a working-set into one CIP-0020 listing page.

    ``page_size`` 0 is unbounded (today's walk). Unknown ``paging`` values
    fail closed to ``append``.
    """
    indices = list(working)
    n = len(indices)
    paging_key = str(paging or "append").strip().lower()
    if paging_key not in _VALID_LIST_PAGING:
        paging_key = "append"
    try:
        size = int(page_size)
    except (TypeError, ValueError):
        size = DEFAULT_LIST_PAGE_SIZE
    if size < 0:
        size = DEFAULT_LIST_PAGE_SIZE
    if size == 0:
        return {
            "page_indices": indices,
            "remaining": 0,
            "page": 1,
            "pages": 1,
            "offset": 0,
            "page_size": 0,
            "working_count": n,
            "paging": paging_key,
        }
    if page is not None:
        try:
            p = int(page)
        except (TypeError, ValueError):
            p = 1
        if p < 1:
            p = 1
        offset = (p - 1) * size
    else:
        try:
            offset = int(offset)
        except (TypeError, ValueError):
            offset = 0
        if offset < 0:
            offset = 0
    pages = max(1, math.ceil(n / size)) if n else 1
    if n and offset >= n:
        offset = (pages - 1) * size
    page_indices = indices[offset : offset + size]
    remaining = max(0, n - offset - len(page_indices))
    page_num = (offset // size) + 1
    return {
        "page_indices": page_indices,
        "remaining": remaining,
        "page": page_num,
        "pages": pages,
        "offset": offset,
        "page_size": size,
        "working_count": n,
        "paging": paging_key,
    }


class WebReviewer:
    """Stateful, widget-free review session for the web backend.

    :param user_file: Name of the YAML configuration file,
        defaults to ``"_referia.yml"``.
    :type user_file: str
    :param directory: Directory that contains the configuration file,
        defaults to ``"."``.  Callers that map a URL path to this directory
        (root-server mode) must validate it with
        ``referia.web.path_safety.safe_path_under_root`` first; this class
        does not re-check path traversal.
    :type directory: str

    Example::

        reviewer = WebReviewer("_referia.yml", "/path/to/review")
        reviewer.set_index(reviewer.index_list()[0])
        value = reviewer.get_value("score")
        reviewer.set_value("score", 5)
        reviewer.save_flows()
    """

    def __init__(
        self,
        user_file: str = "_referia.yml",
        directory: str = ".",
        *,
        allowed_roots: list | None = None,
        compute_profile: str | None = None,
        candidate_paths: list[str] | None = None,
        project_root: str | None = None,
        run_date: date | None = None,
    ) -> None:
        import os
        from pathlib import Path
        from referia.config.interface import Interface
        from referia.assess.data import CustomDataFrame

        self._directory = str(Path(directory).resolve())
        self._operator_compute_profile = compute_profile
        self._operator_run_date = run_date
        self._operator_candidate_paths = (
            list(candidate_paths) if candidate_paths is not None else None
        )
        self._operator_project_root = (
            str(Path(project_root).expanduser().resolve())
            if project_root is not None
            else (
                str(Path(allowed_roots[-1]).expanduser().resolve())
                if allowed_roots
                else self._directory
            )
        )
        # WebReviewer is shared with the HTTP web app (routes.py). Keep the
        # CIP-000A path jail on by default. Trusted local Jupyter/CLI helpers
        # (referia.data.Data, referia.display.Scorer) may pass
        # unbounded_paths=True; this class must not.
        #
        # Default roots: review directory + its parent (sibling ``../info``,
        # ``../pdfpages`` layouts). Callers in root-server mode should also
        # pass the serve ``--root`` via *allowed_roots* so configs under that
        # tree (e.g. ``theses/criteria/``) remain readable.
        _config_dir = Path(self._directory)
        _roots: list[str] = [str(_config_dir), str(_config_dir.parent)]
        if allowed_roots:
            for root in allowed_roots:
                if root is None:
                    continue
                resolved = str(Path(root).expanduser().resolve())
                if resolved not in _roots:
                    _roots.append(resolved)
        self._interface = Interface.from_file(
            user_file, self._directory, allowed_roots=_roots
        )
        self._enforce_no_page_candidate_escalation(self._interface)
        self._study_code: dict[str, dict[str, str]] = {}

        from referia.config.site import load_site_constants

        _stop = None
        if allowed_roots:
            _stop = Path(allowed_roots[-1]).expanduser().resolve()
        self._site_constants = load_site_constants(
            _config_dir,
            config_path=_config_dir / user_file,
            stop=_stop,
        )

        # Data loading resolves file paths relative to CWD, so temporarily
        # switch to the review directory for the duration of the load.
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            self._data = CustomDataFrame.from_flow(
                self._interface,
                compute_profile=self._operator_compute_profile,
                candidate_paths=self._operator_candidate_paths,
                project_root=self._operator_project_root,
                run_date=self._operator_run_date,
            )
        finally:
            os.chdir(_orig)
        self._note_study_code()

        # Jupyter Reviewer registers these while building widgets; web must
        # do the same so soft-fill / extract runs on index change (CoE
        # 2026-10-18_web-reviewer-skips-precompute-soft-fill).
        self._register_review_computes()
        self._log_compute_warnings(user_file)
        self._ensure_compute_target_columns()
        # Widget defaults must exist before precompute: Propose/Name read
        # sigma2 / label_model from the row, not from the rendered widget.
        self._field_defaults: dict[str, Any] = self._build_field_defaults()

        indices = list(self._data.index)
        if indices:
            # set_index triggers compute_pre only when the index *changes*.
            # from_flow often already selects the first row, so the first
            # set_index is a no-op for precompute — run it explicitly below.
            self.set_index(indices[0])
            self._apply_field_defaults()
            self._run_review_precompute()
            self._run_interface_compute()
            self._run_interface_compute_all_rows()
            self._sync_candidate_store_status()

        # Session filter/sort state for display.layout: inline_list (CIP-0010).
        # Seed from ``display.filter_defaults`` when present (Clear restores it).
        self._filter_state: dict[str, Any] = self.get_filter_defaults()
        self._liquid_rows_cache: list[dict] | None = None
        # CIP-0020 listing window (offset / page survive field updates; filters reset).
        self._list_query: dict[str, Any] = {
            "offset": 0,
            "page": None,
            "page_size": None,
        }
        self._mark_persisted()

    @staticmethod
    def _enforce_no_page_candidate_escalation(interface: Any) -> None:
        """Refuse page YAML attempts to enable development profile or candidate_paths."""
        if interface is None:
            return
        try:
            has_cpaths = "candidate_paths" in interface
        except TypeError:
            has_cpaths = False
        if has_cpaths:
            raise ValueError(
                "Page configuration cannot set candidate_paths; "
                "pass --candidate-path at server startup."
            )
        try:
            if (
                "compute_profile" in interface
                and interface["compute_profile"] is not None
                and str(interface["compute_profile"]).strip() == "development"
            ):
                raise ValueError(
                    "Page configuration cannot set compute_profile: development; "
                    "pass --compute-profile development to referia serve."
                )
        except (TypeError, KeyError):
            pass

    def _note_study_code(self) -> None:
        """Note which of the study's own files the stage's functions were loaded from.

        This is done as soon as they are loaded, because the files can change
        while the stage is open. Failing to note them does not close the stage.
        """
        from referia.assess.study_code import loaded_code, named_functions

        if getattr(self, "_operator_compute_profile", None) != "development":
            return
        try:
            self._study_code = loaded_code(
                self._operator_project_root, named_functions(self._interface)
            )
        except (OSError, ValueError) as exc:
            self._study_code = {}
            log.warning("Could not note the study's own code: %s", exc)

    def candidates_used(self) -> list[str]:
        """Return candidate compute names invoked by this reviewer (CIP-002A)."""
        comp = getattr(getattr(self, "_data", None), "_compute", None)
        fn = getattr(comp, "candidates_used", None)
        return list(fn()) if callable(fn) else []

    # ------------------------------------------------------------------
    # Store status (CIP-0044, rule 6)
    # ------------------------------------------------------------------

    def _has_store_status_setting(self) -> bool:
        """Whether the configuration has ``store_status: true``."""
        return (
            "store_status" in self._interface
            and self._interface["store_status"] is True
        )

    def _register_stage_values(self) -> None:
        """Give the data the values that describe the stage, not a record."""
        self._forget_store_status()
        if self._has_store_status_setting():
            self._data._stage_values = {"store_status": self._store_status}

    def _forget_store_status(self) -> None:
        """Have the store status worked out again, as the files may have changed."""
        self._stage_store_status: tuple[list[str], dict] | None = None

    def _store_status(self) -> dict:
        """Status of the stage's stores, worked out when it is first read.

        It is kept until something that can change the files has run, or another
        candidate compute has been used (CIP-002A). It waits for a reader because row
        records are written after the save that they belong to.
        """
        import os

        used = self.candidates_used()
        kept = self._stage_store_status
        if kept is not None and kept[0] == used:
            return kept[1]
        status: dict = {}
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            status = self._data._compute._named_store_status(data=self._data)
        except Exception:
            log.exception("Working out the store status failed")
            self.note_compute_failure("named_store_status")
        finally:
            os.chdir(_orig)
        self._stage_store_status = (used, status)
        return status

    def _sync_candidate_store_status(self) -> None:
        """Annotate ``store_status`` with ``candidates_used`` and ``mixed_settings``.

        ``mixed_settings`` (CIP-0030) lists columns filled with more than one
        combination of settings, read from the stage's row records.
        """
        if "store_status" in getattr(self._data, "_stage_values", {}):
            return
        if "store_status" not in self._data.columns:
            return
        used = self.candidates_used()
        mixed = self._mixed_settings_status()
        if not used and not mixed:
            return
        try:
            cur = self.get_value("store_status")
            if isinstance(cur, dict):
                updated = dict(cur)
                if used:
                    updated["candidates_used"] = {
                        "label": "Unadmitted candidate compute invoked",
                        "names": used,
                    }
                if mixed:
                    updated["mixed_settings"] = mixed
                self._data.set_value_column(updated, "store_status")
        except Exception:
            pass

    def _mixed_settings_status(self) -> dict | None:
        from pathlib import Path

        from .provenance import mixed_settings_status

        user_file = getattr(getattr(self, "_interface", None), "user_file", None)
        if not isinstance(user_file, str) or not user_file:
            return None
        try:
            return mixed_settings_status(Path(self._directory) / user_file, self._data)
        except Exception as exc:
            log.warning(f"Could not read row records for store status: {exc}")
            return None

    # ------------------------------------------------------------------
    # Index management
    # ------------------------------------------------------------------

    def index_list(self) -> list:
        """Return all valid record indices as a plain list."""
        return list(self._data.index)

    def get_index(self) -> Any:
        """Return the currently active record index."""
        return self._data.get_index()

    def _resolve_index_label(self, index: Any) -> Any:
        """Map *index* onto a typed label present in ``index_list()``.

        HTTP/HTMX query parameters arrive as strings. Allocation indices may
        be integers (or other non-str types). Prefer exact membership in the
        data index; otherwise accept a unique match where
        ``str(label) == str(index)``. Does not treat integers as positional
        offsets (see backlog ``2026-10-06_web-index-query-string-type``).

        :param index: Label as provided by the caller (typed or string form).
        :return: The typed label to pass to lynguine ``set_index``.
        :raises KeyError: If no matching label exists (or the string match
            is ambiguous).
        """
        data_index = self._data.index
        try:
            if index in data_index:
                return index
        except TypeError:
            pass

        matches = [idx for idx in self.index_list() if str(idx) == str(index)]
        if len(matches) == 1:
            return matches[0]
        raise KeyError(f'Index "{index}" not found in data')

    def set_index(self, index: Any) -> None:
        """Switch the active record to *index*.

        Accepts typed index labels or their string forms (for example
        ``"2"`` when the allocation index uses integer ``2``).

        Chdirs to the review directory while ``compute_pre`` / ``compute_post``
        run so relative paths in compute specs resolve like Jupyter.
        """
        import os

        label = self._resolve_index_label(index)
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            with self._noting_compute_failures():
                self._data.set_index(label)
        finally:
            os.chdir(_orig)

    # ------------------------------------------------------------------
    # Computes that failed
    # ------------------------------------------------------------------

    @contextmanager
    def _noting_compute_failures(self) -> Generator[None, None, None]:
        """Note which records a compute failed for under ``on_error: empty``.

        Each run of the compute object clears the notices of the run before, so
        they are copied here at once, by record. Notices left by other work, such
        as a button, are dropped first.
        """
        compute = getattr(self._data, "_compute", None)
        if compute is None:
            yield
            return
        compute.on_error_notices = []
        try:
            yield
        finally:
            for notice in compute.on_error_notices:
                self.note_compute_failure(notice["function"], notice["index"])
            compute.on_error_notices = []

    def note_compute_failure(self, function: str = "", index: Any = None) -> None:
        """Note that *function* failed for record *index*, or for the current one."""
        if index is None:
            index = self.get_index()
        failures = self.__dict__.setdefault("_compute_failures", {})
        names = failures.setdefault(index, [])
        if function not in names:
            names.append(function)

    def compute_failures(self) -> dict[Any, list[str]]:
        """The functions that failed and stored an empty value, by record."""
        return {idx: list(names) for idx, names in self.__dict__.get("_compute_failures", {}).items()}

    def take_compute_failures(self) -> list[str]:
        """Return the functions that failed for the record shown, and forget them.

        An ``inline_list`` shows every record, so it gives those of all of them.
        Failures for other records are kept until they are shown.
        """
        failures = self.__dict__.setdefault("_compute_failures", {})
        if self.get_display_layout() == "inline_list":
            taken = [name for names in failures.values() for name in names]
            failures.clear()
            return taken
        return failures.pop(self.get_index(), [])

    # ------------------------------------------------------------------
    # Display layout (CIP-0010)
    # ------------------------------------------------------------------

    def _display_config(self) -> dict:
        """Return the ``display:`` mapping from the interface (or empty)."""
        display = self._interface.get("display") if hasattr(self._interface, "get") else None
        if display is None:
            try:
                display = self._interface["display"] if "display" in self._interface else None
            except Exception:
                display = None
        return display if isinstance(display, dict) else {}

    def get_display_layout(self) -> str:
        """Return ``display.layout`` from config (default ``side_by_side``).

        :raises ValueError: If the configured layout name is unknown.
        """
        display = self._display_config()
        layout = display.get("layout", "side_by_side")
        if layout is None:
            return "side_by_side"
        layout = str(layout)
        if layout not in _VALID_DISPLAY_LAYOUTS:
            raise ValueError(
                f"Unknown display.layout {layout!r}; "
                f"expected one of {sorted(_VALID_DISPLAY_LAYOUTS)}"
            )
        return layout

    def get_display_detail_field(self) -> str | None:
        """Return ``display.detail_field`` for collapsible inline_list row body.

        When set (e.g. ``abstract``), ``render_inline_listing`` wraps that
        column in a closed ``<details>`` under each row. Empty / missing
        values skip the details chrome. Prefer ``get_display_detail_fields``
        when configs list more than one tall column.
        """
        fields = self.get_display_detail_fields()
        return fields[0] if fields else None

    def get_display_detail_fields(self) -> list[str]:
        """Return ``display.detail_fields`` or a one-item list from ``detail_field``."""
        cfg = self._display_config()
        raw = cfg.get("detail_fields")
        out: list[str] = []
        if isinstance(raw, list):
            for item in raw:
                key = str(item or "").strip()
                if key and key not in out:
                    out.append(key)
        elif isinstance(raw, str) and raw.strip():
            out.append(raw.strip())
        if out:
            return out
        single = cfg.get("detail_field")
        if single is None or single == "":
            return []
        return [str(single)]

    def get_display_detail_markdown(self) -> bool:
        """True when listing ``display.detail_field`` should render markdown."""
        raw = self._display_config().get("detail_markdown")
        if isinstance(raw, bool):
            return raw
        if isinstance(raw, str):
            return raw.strip().lower() in {"true", "yes", "1"}
        return False

    def get_display_detail_max_items(self) -> int | None:
        """Cap list entries rendered under each ``detail_field`` ``<details>``.

        ``None`` / missing / non-positive means unbounded (ai-dialogue default).
        Large PDF segmentations should set e.g. ``40`` so Units stays usable.
        """
        raw = self._display_config().get("detail_max_items")
        if raw is None or raw == "":
            return None
        try:
            n = int(raw)
        except (TypeError, ValueError):
            return None
        return n if n > 0 else None

    def get_display_detail_text_chars(self) -> int | None:
        """Cap characters per unit/body string in listing detail text."""
        raw = self._display_config().get("detail_text_chars")
        if raw is None or raw == "":
            return None
        try:
            n = int(raw)
        except (TypeError, ValueError):
            return None
        return n if n > 0 else None

    def get_list_page_size(self, override: int | None = None) -> int:
        """Return ``display.list_page_size`` (default 50). ``0`` is unbounded.

        *override* is a query ``list_page_size`` for this view; it does not
        write YAML.
        """
        if override is not None:
            try:
                n = int(override)
            except (TypeError, ValueError):
                n = None
            else:
                if n >= 0:
                    return n
        raw = self._display_config().get("list_page_size")
        if raw is None or raw == "":
            return DEFAULT_LIST_PAGE_SIZE
        try:
            n = int(raw)
        except (TypeError, ValueError):
            return DEFAULT_LIST_PAGE_SIZE
        return n if n >= 0 else DEFAULT_LIST_PAGE_SIZE

    def get_list_paging(self) -> str:
        """Return ``display.list_paging`` (``append`` | ``page``). Default append."""
        raw = self._display_config().get("list_paging")
        if raw is None or raw == "":
            return "append"
        key = str(raw).strip().lower()
        return key if key in _VALID_LIST_PAGING else "append"

    def remember_list_query(self, query: dict[str, Any] | None) -> None:
        """Store listing window query so field updates stay on this page."""
        self._list_query = {
            "offset": 0,
            "page": None,
            "page_size": None,
            **(query or {}),
        }

    def list_query(self) -> dict[str, Any]:
        """Return the remembered CIP-0020 listing window query."""
        stored = getattr(self, "_list_query", None)
        if not isinstance(stored, dict):
            return {"offset": 0, "page": None, "page_size": None}
        return dict(stored)

    def clear_list_window(self) -> None:
        """Reset listing window to offset 0 / page 1 (filter/sort POST)."""
        self._list_query = {"offset": 0, "page": None, "page_size": None}

    def working_window(
        self,
        offset: int = 0,
        *,
        page: int | None = None,
        page_size: int | None = None,
    ) -> dict[str, Any]:
        """Slice ``working_indices()`` for a CIP-0020 listing GET."""
        return listing_window(
            self.working_indices(),
            page_size=self.get_list_page_size(page_size),
            offset=offset,
            page=page,
            paging=self.get_list_paging(),
        )

    def get_filter_specs(self) -> list:
        """Return ``filters:`` specs from the interface (may be empty)."""
        specs = self._interface.get("filters") if hasattr(self._interface, "get") else None
        if specs is None:
            try:
                specs = self._interface["filters"] if "filters" in self._interface else []
            except Exception:
                specs = []
        return specs if isinstance(specs, list) else []

    def get_sort_specs(self) -> list:
        """Return ``sort:`` specs from the interface (may be empty)."""
        specs = self._interface.get("sort") if hasattr(self._interface, "get") else None
        if specs is None:
            try:
                specs = self._interface["sort"] if "sort" in self._interface else []
            except Exception:
                specs = []
        return specs if isinstance(specs, list) else []

    def get_filter_defaults(self) -> dict[str, Any]:
        """Return resolved ``display.filter_defaults`` (session start / Clear).

        Relative date tokens ``today``, ``today-30d``, ``today+30d`` become
        ISO calendar dates, counted from the page's date. Boolean values
        become ``\"true\"`` / ``\"false\"`` strings to match the filter-bar
        form state.
        """
        raw = self._display_config().get("filter_defaults")
        if not isinstance(raw, dict):
            return {}
        return resolve_filter_defaults(
            raw, today=self.run_date, filter_specs=self.get_filter_specs()
        )

    def get_filter_state(self) -> dict[str, Any]:
        """Return the current session filter/sort UI state."""
        if not hasattr(self, "_filter_state") or self._filter_state is None:
            self._filter_state = self.get_filter_defaults()
        return self._filter_state

    def set_filter_state(self, state: dict[str, Any] | None) -> None:
        """Replace session filter/sort UI state."""
        self._filter_state = dict(state or {})
        self._liquid_rows_cache = None

    def clear_filters(self) -> None:
        """Restore session filters to ``display.filter_defaults`` (or empty)."""
        self._filter_state = self.get_filter_defaults()
        self._liquid_rows_cache = None

    def working_indices(self) -> list:
        """Indices after applying session filters and sort (tall working set)."""
        indices = list(self.index_list())
        state = self.get_filter_state()
        saved = None
        try:
            saved = self.get_index()
        except Exception:
            pass

        def _cell(idx: Any, field: str) -> Any:
            try:
                self.set_index(idx)
                return self.get_value(field)
            except Exception:
                try:
                    row = self.get_row_data()
                    return row.get(field)
                except Exception:
                    return None

        try:
            for spec in self.get_filter_specs():
                if not isinstance(spec, dict):
                    continue
                field = spec.get("field")
                if not field:
                    continue
                ftype = str(spec.get("type") or "categorical")
                constraint = state.get(field)
                if ftype == "boolean":
                    # Accept Any/any/empty; capitalised YAML ``Any`` used to
                    # fall through and behave like False (not == "true").
                    if constraint is None or str(constraint).strip().lower() in (
                        "",
                        "any",
                    ):
                        continue
                    want_true = str(constraint).strip().lower() == "true"
                    # Missing/NaN complete counts as not done (matches UI checkbox).
                    indices = [
                        idx
                        for idx in indices
                        if (
                            self._coerce_bool_cell(_cell(idx, field)) is True
                        )
                        is want_true
                    ]
                elif ftype == "presence":
                    if constraint is None:
                        continue
                    mode = str(constraint).strip().lower()
                    if mode not in ("filled", "empty"):
                        continue
                    empty_values = spec.get("empty_values") or ()
                    want_empty = mode == "empty"
                    indices = [
                        idx
                        for idx in indices
                        if self._is_empty_cell(_cell(idx, field), empty_values)
                        is want_empty
                    ]
                elif ftype == "date_range":
                    if not isinstance(constraint, dict):
                        continue
                    after = constraint.get("after") or None
                    before = constraint.get("before") or None
                    if not after and not before:
                        continue
                    kept = []
                    for idx in indices:
                        raw = _cell(idx, field)
                        try:
                            ts = pd.to_datetime(raw, errors="coerce")
                        except Exception:
                            ts = pd.NaT
                        # Undated rows stay visible so schedule gaps can be
                        # filled (seasonal catalog: missing when/due/event).
                        if pd.isna(ts):
                            kept.append(idx)
                            continue
                        if after:
                            try:
                                if ts < pd.to_datetime(after):
                                    continue
                            except Exception:
                                continue
                        if before:
                            try:
                                if ts > pd.to_datetime(before):
                                    continue
                            except Exception:
                                continue
                        kept.append(idx)
                    indices = kept
                elif ftype == "contains":
                    if not isinstance(constraint, dict):
                        continue
                    query = str(constraint.get("query") or "").strip()
                    if not query:
                        continue
                    mode = str(constraint.get("mode") or "words").lower()
                    if mode not in ("words", "exact"):
                        mode = "words"
                    indices = [
                        idx
                        for idx in indices
                        if self._contains_match(_cell(idx, field), query, mode)
                    ]
                else:
                    selected = constraint
                    if not selected:
                        continue
                    if not isinstance(selected, (list, set, tuple)):
                        selected = [selected]
                    selected_strs = {str(v) for v in selected}
                    indices = [
                        idx
                        for idx in indices
                        if str(_cell(idx, field)) in selected_strs
                    ]

            sort_key = state.get("_sort")
            sort_specs = self.get_sort_specs()
            if sort_key and isinstance(sort_key, str) and ":" in sort_key:
                field, order = sort_key.rsplit(":", 1)
                sort_specs = [{"field": field, "order": order}]
            if sort_specs:
                # Stable multi-key sort from last key to first.
                for spec in reversed(sort_specs):
                    if not isinstance(spec, dict):
                        continue
                    field = spec.get("field")
                    if not field:
                        continue
                    order = str(spec.get("order") or "asc").lower()
                    reverse = order == "desc"

                    def _sort_val(idx: Any, _field: str = field) -> Any:
                        val = _cell(idx, _field)
                        try:
                            ts = pd.to_datetime(val, errors="coerce")
                            if not pd.isna(ts):
                                return (0, ts)
                        except Exception:
                            pass
                        if val is None:
                            return (2, "")
                        return (1, str(val))

                    indices = sorted(indices, key=_sort_val, reverse=reverse)
        finally:
            if saved is not None:
                try:
                    self.set_index(saved)
                except Exception:
                    pass
        return indices

    def navigation_filters_active(self) -> bool:
        """True when ``filters:`` or ``display.filter_defaults`` are configured."""
        if self.get_filter_specs():
            return True
        return bool(self._display_config().get("filter_defaults"))

    @contextmanager
    def _review_hooks_suspended(self) -> Generator[None, None, None]:
        """Disable ``type: precompute`` / ``postcompute`` hooks for a scan.

        Filter evaluation moves the index across every row; firing review
        hooks on each move would run per-row computes the reviewer never
        asked for. Filters read stored values instead.
        """
        data = self._data
        pre = getattr(data, "_precompute", None)
        post = getattr(data, "_postcompute", None)
        try:
            data._precompute = []
            data._postcompute = []
            yield
        finally:
            data._precompute = pre
            data._postcompute = post

    def navigation_indices(self) -> list:
        """Records the form-layout selector steps through.

        ``working_indices()`` (filters, then sort) when ``filters:`` or
        ``display.filter_defaults`` are configured; ``index_list()``
        otherwise. Blank boolean cells count as false, so an undecided row
        is excluded by a ``true`` filter.
        """
        if not self.navigation_filters_active():
            return self.index_list()
        with self._review_hooks_suspended():
            return self.working_indices()

    @staticmethod
    def _coerce_bool_cell(val: Any) -> bool | None:
        """Map a cell to True/False/None for tristate boolean filters."""
        import math

        if val is None:
            return None
        if isinstance(val, bool):
            return val
        if isinstance(val, float) and math.isnan(val):
            return None
        if isinstance(val, (int, float)) and val in (0, 1):
            return bool(val)
        text = str(val).strip().lower()
        if text in ("true", "1", "yes"):
            return True
        if text in ("false", "0", "no"):
            return False
        return None

    @staticmethod
    def _is_empty_cell(
        val: Any, empty_values: Iterable[Any] | None = ()
    ) -> bool:
        """Return True when *val* counts as empty for ``type: presence`` filters.

        Empty covers ``None``, NaN/NA, blank-after-strip strings, strings
        matching an entry of *empty_values* after stripping, and zero-length
        containers (``list``, ``tuple``, ``dict``, ``set``, ``frozenset``,
        ``numpy.ndarray``). Everything else — including ``0``, ``0.0`` and
        ``False`` — is filled.
        """
        if val is None or val is pd.NA or val is pd.NaT:
            return True
        if isinstance(val, np.ndarray):
            if val.ndim == 0:
                return WebReviewer._is_empty_cell(val.item(), empty_values)
            return len(val) == 0
        if isinstance(val, (float, np.floating)) and math.isnan(float(val)):
            return True
        if isinstance(val, str):
            stripped = val.strip()
            if not stripped:
                return True
            if empty_values:
                if isinstance(empty_values, (str, bytes)):
                    sentinels = {str(empty_values).strip()}
                else:
                    sentinels = {
                        str(item).strip()
                        for item in empty_values
                        if item is not None
                    }
                if stripped in sentinels:
                    return True
            return False
        if isinstance(val, (list, tuple, dict, set, frozenset)):
            return len(val) == 0
        return False

    @staticmethod
    def _contains_match(val: Any, query: str, mode: str = "words") -> bool:
        """Case-insensitive contains match for ``type: contains`` filters.

        *exact*: query appears as a contiguous substring.
        *words*: every whitespace-separated token appears somewhere in the value.
        """
        hay = str(val if val is not None else "").casefold()
        needle = (query or "").strip().casefold()
        if not needle:
            return True
        if mode == "exact":
            return needle in hay
        tokens = [t for t in needle.split() if t]
        if not tokens:
            return True
        return all(token in hay for token in tokens)

    def get_rows(self) -> list[dict]:
        """Build Liquid ``rows`` from the filtered+sorted tall working set.

        Each element is a plain dict of column values for one index, plus
        ``_index`` holding the record index label.
        """
        saved = None
        try:
            saved = self.get_index()
        except Exception:
            pass
        rows: list[dict] = []
        try:
            for idx in self.working_indices():
                self.set_index(idx)
                row = dict(self.get_row_data())
                row["_index"] = idx
                rows.append(row)
        finally:
            if saved is not None:
                try:
                    self.set_index(saved)
                except Exception:
                    pass
        return rows

    # ------------------------------------------------------------------
    # Value access
    # ------------------------------------------------------------------

    def _iter_review_widget_specs(self, entries: list | None = None):
        """Yield field-bearing widget specs, including nested ``Section``s."""
        if entries is None:
            entries = self._review_raw()
        for spec in entries or []:
            if not isinstance(spec, dict):
                continue
            if spec.get("type") in _CLUSTER_TYPES:
                sub = spec.get(
                    "entries",
                    spec.get("children", spec.get("specifications", [])),
                )
                yield from self._iter_review_widget_specs(
                    sub if isinstance(sub, list) else [sub]
                )
                continue
            yield spec

    def _build_field_defaults(self) -> dict[str, Any]:
        """Collect per-field defaults from ``review:`` widget specs.

        Honour explicit ``default:`` / ``value:`` / ``args.default`` (Jupyter
        parity), including widgets nested in ``Section``. Checkbox and Flag
        widgets default to ``False`` when unset so incomplete work is an
        explicit boolean rather than missing/NaN.

        A string (or ``default.source``) is a *column source*, not a literal:
        Jupyter copies that column into the widget when the output cell is
        empty.  Storing the source name as the value made Start show
        ``scheduledStartTime`` instead of the interview-setup time.
        """
        defaults: dict[str, Any] = {}
        sources: dict[str, str] = {}
        # An implicit False would count as "filled" and block soft-fill of
        # flags that top-level ``compute:`` owns (e.g. section ``present``).
        top = self._interface["compute"] if "compute" in self._interface else []
        if isinstance(top, dict):
            top = [top]
        soft_filled = set(self._compute_field_names(list(top or [])))
        for spec in self._iter_review_widget_specs():
            if not isinstance(spec, dict):
                continue
            field = spec.get("field")
            if not field:
                continue
            field = str(field)
            if "default" in spec:
                detail = spec["default"]
                if isinstance(detail, dict):
                    if "value" in detail:
                        defaults[field] = detail["value"]
                    source = detail.get("source")
                    if isinstance(source, str) and source:
                        sources[field] = source
                elif isinstance(detail, str):
                    sources[field] = detail
                else:
                    defaults[field] = detail
                continue
            args = spec.get("args") if isinstance(spec.get("args"), dict) else {}
            if "default" in args:
                defaults[field] = args["default"]
                continue
            if "value" in spec:
                defaults[field] = spec["value"]
                continue
            if spec.get("type") in {"Checkbox", "Flag"} and field not in soft_filled:
                defaults[field] = False
        self._field_default_sources = sources
        return defaults

    def _cell_is_missing(self, val: Any) -> bool:
        import math
        import numpy as np

        try:
            if val is None:
                return True
            if isinstance(val, float) and math.isnan(val):
                return True
            if isinstance(val, (np.floating,)) and np.isnan(val):
                return True
            if isinstance(val, np.datetime64) and np.isnat(val):
                return True
            if pd.api.types.is_scalar(val) and pd.isnull(val):
                return True
        except (TypeError, ValueError):
            return False
        return False

    def _mapped_column(self, name: str) -> str:
        """Resolve a Liquid/widget name to a store column via mapping aliases."""
        try:
            columns = list(self._data.columns)
        except Exception:
            columns = []
        if name in columns:
            return name
        mapped = self._row_mapping_aliases().get(name)
        if mapped and mapped in columns:
            return mapped
        return name

    def _source_default_value(self, source: str) -> Any:
        """Return the current row's value for a default source column."""
        resolved = self._mapped_column(source)
        try:
            known = resolved in self._data.columns or resolved == getattr(
                self._data.index, "name", None
            )
        except Exception:
            known = False
        if not known:
            return None
        if resolved == getattr(self._data.index, "name", None):
            try:
                return self.get_index()
            except Exception:
                return None
        self._data.set_column(resolved)
        val = self._data.get_value()
        if self._cell_is_missing(val):
            return None
        return val

    def _fallback_default(self, column: str) -> Any:
        """Literal widget default, or the value of a configured source column."""
        defaults = getattr(self, "_field_defaults", None) or {}
        if column in defaults:
            return defaults[column]
        sources = getattr(self, "_field_default_sources", None) or {}
        if column in sources:
            return self._source_default_value(sources[column])
        return None

    def _write_default_if_missing(
        self, column: str, value: Any, ismutable
    ) -> None:
        try:
            if column not in self._data.columns:
                return
            if callable(ismutable) and ismutable(column) is False:
                return
            self._data.set_column(column)
            if not self._cell_is_missing(self._data.get_value()):
                return
            if value is None or self._cell_is_missing(value):
                return
            self.set_value(column, value)
        except Exception as exc:
            log.debug("Could not apply default for %r: %s", column, exc)

    def _apply_field_defaults(self) -> None:
        """Write widget defaults into empty output cells on the current row.

        Compute ``row_args`` reads the DataFrame, not ``get_value()``, so
        display-only defaults would leave Propose/Name seeing ``None``.
        """
        defaults = getattr(self, "_field_defaults", None) or {}
        sources = getattr(self, "_field_default_sources", None) or {}
        ismutable = getattr(self._data, "ismutable", None)
        for column, value in defaults.items():
            self._write_default_if_missing(column, value, ismutable)
        for column, source in sources.items():
            if column in defaults:
                continue
            self._write_default_if_missing(
                column, self._source_default_value(source), ismutable
            )

    @staticmethod
    def _schedule_date_digits(val: Any) -> str:
        """Normalise DatePicker YYYYMMDD, ISO, or date objects to YYYYMMDD digits."""
        if val is None:
            return ""
        strftime = getattr(val, "strftime", None)
        if callable(strftime):
            try:
                return strftime("%Y%m%d")
            except Exception:
                pass
        text = str(val).strip()
        if not text or text.lower() in {"nan", "nat", "none", "<na>"}:
            return ""
        digits = "".join(ch for ch in text if ch.isdigit())
        return digits[:8] if len(digits) >= 8 else digits

    def _schedule_view_value(self, column: str) -> Any:
        """CIP-001C view: ``when`` = event else due; ``on_today`` is OR-today.

        ``event`` / ``due`` live on the output partition. ``input.compute``
        runs before that join, so these are derived here, not stored.
        """
        event = self._schedule_date_digits(self.get_value("event"))
        due = self._schedule_date_digits(self.get_value("due"))
        today = self._schedule_date_digits(self.get_value("today"))
        when = event or due
        if column == "when":
            return when or None
        if today and ((event and event == today) or (due and due == today)):
            return "true"
        return "false"

    def get_value(self, column: str) -> Any:
        """Return the current value of *column* for the active record.

        NaN values (pandas sentinel for missing data) are normalised to
        ``None`` so renderers and callers can use a simple ``is None`` check
        rather than having to handle every numpy/pandas NaN variant.  This
        mirrors what the Jupyter interface achieves via ``remove_nan()``
        before passing values to widgets.

        When the cell is missing, apply a review-widget default when one is
        configured (or Checkbox/Flag → ``False``).

        :param column: Name of the data column.
        :return: The stored value, with NaN replaced by ``None`` (or default).
        """
        if column in ("when", "on_today"):
            return self._schedule_view_value(column)
        resolved = self._mapped_column(column)
        stage_values = getattr(self._data, "_stage_values", None) or {}
        if resolved in stage_values:
            return stage_values[resolved]()
        try:
            known = resolved in self._data.columns or resolved == getattr(
                self._data.index, "name", None
            )
        except Exception:
            known = False
        if not known:
            site = getattr(self, "_site_constants", None) or {}
            if resolved in site:
                return site[resolved]
            return self._fallback_default(column)
        if resolved == getattr(self._data.index, "name", None) and resolved not in getattr(
            self._data, "columns", []
        ):
            try:
                val = self.get_index()
            except Exception:
                val = None
        else:
            self._data.set_column(resolved)
            val = self._data.get_value()
        if self._cell_is_missing(val):
            fallback = self._fallback_default(column)
            if fallback is not None:
                return fallback
            return None
        return val

    def get_row_data(self) -> dict:
        """Return all column values for the current record as a plain dict.

        Unlike :meth:`get_value`, which requires knowing the column name in
        advance, this returns the entire row so that callers (e.g. the
        renderer) can look up any column—including those used in
        ``visible_if`` conditions that have no corresponding widget.

        Values are read with :meth:`get_value` rather than ``to_pandas()``.
        ``to_pandas()`` joins every flow into one frame and raises when
        allocation and scores share column names, which would blank Liquid
        substitutions (``{{q1Question}}`` and similar constants).
        ``get_value`` is the same path Jupyter Liquid uses, including
        parameter columns from ``global_consts``.

        Mapping aliases from ``_name_column_map`` and from the interface
        ``input`` / ``output`` mapping (for example ``Title`` → ``Project title``,
        or ``number`` → the index column) are copied into the dict as well.
        Jupyter Liquid uses :meth:`lynguine.assess.data.CustomDataFrame.mapping`;
        the web renderer looks up ``{{Title}}`` by key, so aliases must be
        present or those substitutions go empty.  Index fields are often
        absent from ``_name_column_map`` even when they appear in YAML.
        """
        try:
            columns = list(self._data.columns)
        except Exception:
            return {}

        allow = getattr(self, "_listing_row_fields", None)
        if allow is not None:
            columns = [col for col in columns if col in allow]

        result: dict = {}
        for col in columns:
            try:
                result[col] = self.get_value(col)
            except Exception:
                result[col] = None

        for name in getattr(self._data, "_stage_values", None) or {}:
            if name not in result and (allow is None or name in allow):
                result[name] = self.get_value(name)

        for derived in ("when", "on_today"):
            if derived not in result:
                try:
                    result[derived] = self.get_value(derived)
                except Exception:
                    result[derived] = None

        try:
            idx_name = getattr(self._data.index, "name", None)
            if idx_name and idx_name not in result:
                result[idx_name] = self.get_index()
        except Exception:
            idx_name = None

        for name, column in self._row_mapping_aliases().items():
            if allow is not None and name not in allow and column not in allow:
                continue
            if name in result:
                continue
            if column in result:
                result[name] = result[column]
                continue
            try:
                result[name] = self.get_value(column)
            except Exception:
                if column == idx_name:
                    result[name] = self.get_index()
                else:
                    result[name] = None
        site = getattr(self, "_site_constants", None) or {}
        for key, value in site.items():
            result.setdefault(key, value)
        return result

    def _row_mapping_aliases(self) -> dict:
        """Name → column aliases for Liquid keys on the current row."""
        aliases: dict = {}
        name_map = getattr(self._data, "_name_column_map", None)
        if isinstance(name_map, dict):
            aliases.update(name_map)
        for key in ("input", "output", "allocation", "scores"):
            try:
                block = self._interface[key] if key in self._interface else None
            except Exception:
                block = None
            if isinstance(block, dict):
                mapping = block.get("mapping")
                if isinstance(mapping, dict):
                    aliases.update(mapping)
        return aliases

    def set_value(self, column: str, value: Any) -> None:
        """Update *column* for the active record and run on-change logic.

        If the new value is identical to the stored value the call is a no-op.

        :param column: Name of the data column.
        :param value: New value to store.
        """
        self._data.set_column(column)
        old_value = self._data.get_value()
        if value != old_value:
            self._data.set_value(value)
            self._value_updated(column)

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save_flows(self) -> dict:
        """Persist current data to the configured output files.

        If any store file changed on disk since it was loaded (or last
        saved), the stores are reloaded first and only the cells edited in
        this session are re-applied, so edits made outside the server
        survive.  When the same cell changed both on disk and here, the
        value from this session wins and the cell is reported.

        File paths in the interface may be relative; chdir to the review
        directory so they resolve to the same location used by ``from_flow``.

        :return: ``{"merged": bool, "conflicts": [str, ...]}`` describing
            whether external changes were merged and which cells were
            edited in both places.
        """
        import os

        self._assert_stores_writable()
        report: dict = {"merged": False, "conflicts": []}
        if self._changed_store_files():
            report = self._merge_external_changes()
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            self._data.save_flows()
        finally:
            os.chdir(_orig)
        self._mark_persisted()
        self._forget_store_status()
        return report

    def save_cache_flows(self) -> None:
        """Persist only cache partitions to their configured checkpoint stores."""
        import os

        self._assert_stores_writable()
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            self._data.save_cache_flows()
        finally:
            os.chdir(_orig)
        cache_types = [
            typ for typ in self._data.writable_store_types()
            if typ in self._data.types["cache"]
        ]
        self._mark_persisted(cache_types)
        self._forget_store_status()

    # -- External-edit detection (save merges, stale reload) ------------

    def _assert_stores_writable(self) -> None:
        """In a variant folder, refuse to save through a store shared with the primary run.

        A variant links the stores of the stages it shares with the primary
        study, so saving an upstream page there would overwrite the primary
        run. Raises :class:`~referia.assess.variants.SharedStoreError` before
        anything is written. A primary study is unaffected.
        """
        from pathlib import Path
        from referia.assess.store_merge import store_paths
        from referia.assess.variants import assert_writable_store, find_variant_root

        root = find_variant_root(self._directory)
        data = getattr(self, "_data", None)
        if root is None or not hasattr(data, "writable_store_types"):
            return
        stores = store_paths(self._interface, data.writable_store_types(), Path(self._directory))
        for paths in stores.values():
            for path in paths:
                assert_writable_store(path, root)

    def _store_files(self) -> dict:
        """Store files for every input and writable flow type, keyed by type."""
        from pathlib import Path
        from referia.assess.store_merge import store_paths

        data = self._data
        types = list(data.types["input"]) + data.writable_store_types()
        return store_paths(self._interface, types, Path(self._directory))

    def _mark_persisted(self, types: list | None = None) -> None:
        """Record store stamps and snapshot writable partitions as on disk.

        With *types*, only those partitions are re-snapshotted (used after a
        cache-only save, where output edits are still unsaved).
        """
        from referia.assess.store_merge import file_stamp

        data = getattr(self, "_data", None)
        if data is None or not hasattr(data, "writable_store_types"):
            return
        writable = data.writable_store_types()
        snapshot = dict(getattr(self, "_store_snapshot", {})) if types is not None else {}
        for typ in (writable if types is None else types):
            if typ in writable:
                snapshot[typ] = data.store_partition(typ).copy()
        self._store_snapshot = snapshot
        self._store_stamps = {
            path: file_stamp(path)
            for paths in self._store_files().values()
            for path in paths
        }

    def _changed_store_files(self) -> list:
        """Store files whose content changed since they were last stamped."""
        from referia.assess.store_merge import stamp_changed

        stamps = getattr(self, "_store_stamps", None)
        if stamps is None or not hasattr(getattr(self, "_data", None), "writable_store_types"):
            return []
        return [path for path, stamp in stamps.items() if stamp_changed(path, stamp)]

    def has_unsaved_changes(self) -> bool:
        """True when any writable partition differs from its last-saved snapshot."""
        from referia.assess.store_merge import partition_changed

        snapshot = getattr(self, "_store_snapshot", None)
        if snapshot is None:
            return False
        data = self._data
        return any(
            partition_changed(data.store_partition(typ), snapshot.get(typ))
            for typ in data.writable_store_types()
        )

    def refresh_if_stale(self) -> bool:
        """Reload on a new day, or when store files changed, if nothing here is unsaved.

        Called by the web app before serving a cached reviewer so pages
        show edits made outside the server, and today's date (CIP-0046).
        With unsaved edits the reload is left to :meth:`save_flows`, which
        merges instead, and the page keeps its date.

        :return: True if the data was reloaded.
        """
        today = dates.utc_today() if self.run_date is not None else None
        if today == self.run_date and not self._changed_store_files():
            return False
        if getattr(self, "_pending_row_records", None) or self.has_unsaved_changes():
            return False
        self.load_flows(reload=True, run_date=today)
        return True

    def _merge_external_changes(self) -> dict:
        """Reload changed stores and re-apply this session's edits on top."""
        import pandas as pd
        from referia.assess.store_merge import (
            MISSING, cells_equal, changed_cells, changed_keys, lookup, partition_changed,
        )

        old_data = self._data
        snapshot = dict(getattr(self, "_store_snapshot", {}))
        edited = {
            typ: old_data.store_partition(typ).copy()
            for typ in old_data.writable_store_types()
        }
        self.load_flows(reload=True)
        fresh = self._data
        fresh_types = set(fresh.writable_store_types())
        conflicts: list[str] = []

        def note_conflict(disk_value, old_value, new_value, label):
            if disk_value is not MISSING and not cells_equal(disk_value, old_value) \
                    and not cells_equal(disk_value, new_value):
                conflicts.append(label)

        for typ, now in edited.items():
            if typ not in fresh_types:
                continue
            old = snapshot.get(typ)
            disk = fresh.store_partition(typ)
            if isinstance(now, pd.Series):
                for key in changed_keys(now, old):
                    note_conflict(lookup(disk, key), lookup(old, key), now[key], str(key))
                    try:
                        fresh.set_column(key)
                        fresh.set_value(now[key])
                    except KeyError:
                        conflicts.append(f"{key} (no longer in the data; not saved)")
            elif (
                fresh.is_series_store(typ)
                or not now.index.is_unique
                or not isinstance(disk, pd.DataFrame)
                or not disk.index.is_unique
            ):
                if partition_changed(now, old):
                    if partition_changed(disk, old):
                        conflicts.append(f"all of '{typ}' (edited in both places; this session's copy kept)")
                    fresh.replace_store_partition(typ, now)
            else:
                for index, column in changed_cells(now, old):
                    value = now.at[index, column]
                    if index not in fresh.index or column not in fresh.columns:
                        conflicts.append(f"{index} / {column} (no longer in the data; not saved)")
                        continue
                    note_conflict(
                        lookup(disk, index, column), lookup(old, index, column),
                        value, f"{index} / {column}",
                    )
                    try:
                        fresh.set_cell(index, column, value)
                    except KeyError:
                        conflicts.append(f"{index} / {column} (could not be written; not saved)")

        self._liquid_rows_cache = None
        return {"merged": True, "conflicts": conflicts}

    @property
    def run_date(self) -> date | None:
        """The date that the flows were given when they loaded (CIP-0046)."""
        return getattr(self, "_operator_run_date", None)

    def load_flows(self, reload: bool = False, *, run_date: date | None = None) -> None:
        """Reload data from the configured source files.

        Re-creates ``self._data`` from the interface configuration, preserving
        the current index when *reload* is True.

        :param reload: If True, attempt to restore the active index after
            reloading.  Defaults to False.
        :type reload: bool
        :param run_date: A new date for the page. By default it keeps its own.
        """
        import os
        from referia.assess.data import CustomDataFrame

        self._enforce_no_page_candidate_escalation(self._interface)
        current_index = self._data.get_index() if reload else None
        if run_date is None:
            run_date = self.run_date
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            self._data = CustomDataFrame.from_flow(
                self._interface,
                compute_profile=getattr(self, "_operator_compute_profile", None),
                candidate_paths=getattr(self, "_operator_candidate_paths", None),
                project_root=getattr(self, "_operator_project_root", self._directory),
                run_date=run_date,
            )
        finally:
            os.chdir(_orig)
        if run_date != self.run_date:
            self._move_to_date(run_date)
        self._note_study_code()

        self._compute_failures = {}
        self._register_review_computes()
        self._ensure_compute_target_columns()
        self._field_defaults = self._build_field_defaults()
        # Cohort Liquid ``{% for row in rows %}`` must not keep pre-reload
        # totals after scores CSV / joined data change on disk.
        self._liquid_rows_cache = None

        indices = list(self._data.index)
        if current_index is not None and current_index in indices:
            self.set_index(current_index)
        elif indices:
            self.set_index(indices[0])
        self._apply_field_defaults()
        # Same as __init__: from_flow may already hold this index so set_index
        # skips compute_pre — force review precomputes after reload.
        self._run_review_precompute()
        self._run_interface_compute()
        self._run_interface_compute_all_rows()
        self._mark_persisted()

    def _move_to_date(self, run_date: date | None) -> None:
        """Take *run_date*, and move filters that still have their relative default."""
        before = self.get_filter_defaults()
        self._operator_run_date = run_date
        state = getattr(self, "_filter_state", None)
        if state is None:
            return
        for name, value in self.get_filter_defaults().items():
            if name in state and state[name] == before.get(name):
                state[name] = value

    # ------------------------------------------------------------------
    # Widget spec extraction
    # ------------------------------------------------------------------

    def get_widget_specs(self) -> list[dict]:
        """Return a flat ordered list of widget spec dicts.

        Walks the ``review`` and ``viewer`` sections of the interface config
        and expands cluster entries recursively (including ``Section``
        children).  Each item in the returned list has at least a ``"type"``
        key and, for field-bearing widgets, a ``"field"`` key.

        :return: Ordered list of widget spec dicts (viewer first, then review).
        """
        specs: list[dict] = []
        self._flatten_entries(self._viewer_raw(), specs, preserve_sections=False)
        self._flatten_entries(self._review_raw(), specs, preserve_sections=False)
        return specs

    def get_viewer_specs(self, view_options=None) -> list[dict]:
        """Return widget specs from the ``viewer`` section only.

        When *view_options* selects ``compose=stacked``, ancestor viewers are
        wrapped as inherited ``Section`` nodes (CIP-0018).  ``type: Section``
        in this interface's own ``viewer`` is kept as a tree node so the web
        renderer can wrap each figure group in a collapsible ``<details>``.
        ``get_widget_specs`` still returns a flat leaf list.

        :return: Ordered list of viewer widget spec dicts and Section nodes.
        """
        stacked = self._stacked_interface_specs(view_options)
        if stacked is not None:
            specs: list[dict] = []
            self._flatten_entries(stacked[0], specs, preserve_sections=True)
            return specs
        specs = []
        self._flatten_entries(self._viewer_raw(), specs, preserve_sections=True)
        return specs

    def get_review_specs(self, view_options=None) -> list[dict]:
        """Return review specs for form rendering.

        ``type: Section`` clusters are kept as nested nodes
        (``title`` + ``entries``) so the web renderer can wrap each group in
        a collapsible ``<details>``.  Other cluster types are still flattened.

        Stacked inherit (CIP-0018) prepends ancestor review as inherited
        Sections; default ignore of parent ``review`` is unchanged for link mode.

        :return: Ordered list of leaf widgets and Section clusters.
        """
        stacked = self._stacked_interface_specs(view_options)
        if stacked is not None:
            specs: list[dict] = []
            self._flatten_entries(stacked[1], specs, preserve_sections=True)
            return specs
        specs = []
        self._flatten_entries(self._review_raw(), specs, preserve_sections=True)
        return specs

    def execute_fields(self) -> list[str]:
        """Return ordered ``execute`` PopulateButton field names for this stage (CIP-002D)."""
        fn = getattr(self._interface, "execute_fields", None)
        if callable(fn):
            return list(fn())
        raw_data = getattr(self._interface, "_data", None)
        raw = raw_data.get("execute") if isinstance(raw_data, dict) else None
        if raw is None and (not isinstance(raw_data, dict) or "execute" not in raw_data):
            return []
        if not isinstance(raw, list):
            raise ValueError(
                f"'execute' must be a list of PopulateButton field names, "
                f"got {type(raw).__name__}"
            )
        out: list[str] = []
        for item in raw:
            if not isinstance(item, str) or not item.strip():
                raise ValueError(
                    f"'execute' entries must be non-empty strings, got {item!r}"
                )
            out.append(item.strip())
        return out

    def resolve_execute_specs(self) -> list[dict]:
        """Resolve each ``execute`` entry to its ``PopulateButton`` spec in ``review``.

        Walks this stage's flattened ``review`` specs (including nested
        ``Section`` clusters and expanded templates). Raises ``KeyError`` if
        any declared ``execute`` field name does not match a ``PopulateButton``.
        """
        names = self.execute_fields()
        if not names:
            return []
        leaves: list[dict] = []
        self._flatten_entries(self._review_raw(), leaves, preserve_sections=False)
        by_field: dict[str, dict] = {}
        for spec in leaves:
            if spec.get("type") == "PopulateButton" and spec.get("field"):
                field_name = str(spec["field"])
                by_field.setdefault(field_name, spec)
        resolved: list[dict] = []
        missing = [name for name in names if name not in by_field]
        if missing:
            raise KeyError(
                f"execute references unknown PopulateButton field(s): "
                f"{', '.join(missing)}"
            )
        for name in names:
            resolved.append(by_field[name])
        return resolved

    def _stacked_interface_specs(self, view_options=None):
        from referia.config.inherit_view import (
            InheritViewOptions,
            compose_viewer_review,
        )

        opts = view_options or InheritViewOptions()
        return compose_viewer_review(
            self._interface,
            opts,
            href_for_layer=lambda layer: self._inherit_layer_href(layer, opts),
        )

    def _inherit_layer_href(self, layer, options) -> str:
        from referia.config.inherit_view import layer_href

        index = None
        try:
            index = self.get_index()
        except Exception:
            index = None
        return layer_href(
            self._directory, layer, options, index=index
        )

    def list_url_entries(self) -> list[dict]:
        """Resolve ``urls:`` entries for the current record.

        Jupyter opens these with ``webbrowser.open``.  The web panel renders
        them as ``<a target="_blank">`` links.

        :return: List of ``{"href": str, "label": str}`` dicts.
        """
        from unidecode import unidecode

        from referia.util.misc import renderable, tallyable

        entries: list[dict] = []
        for view in self._interface_section("urls"):
            if not isinstance(view, dict) or "url" not in view:
                continue
            try:
                urlterm = self._extract_url_term(view, renderable, tallyable)
                href = unidecode(str(view["url"]) + urlterm.replace(" ", "%20"))
            except Exception as exc:
                log.debug("Could not resolve url entry %r: %s", view, exc)
                continue
            if not href:
                continue
            entries.append({"href": href, "label": href})
        return entries

    def list_pdf_entries(self) -> list[dict]:
        """Describe the local documents (``DOCUMENT_KINDS``) for the current record.

        Paths are resolved on the server; the returned dicts are metadata for
        the document panel.  Serving goes through ``/record-document/{kind}/{n}``.

        Entries are listed by kind (in the order of ``DOCUMENT_KINDS``)
        then config order, unless a view sets a numeric ``order``: entries are
        then stably sorted by ``order`` (missing counts as 0), so e.g.
        ``order: 100`` on the whole-application ``localpdf`` moves it after
        the extracted sections.

        A ``localpdf`` entry whose record names a file that is not on disk has
        ``fetch: True`` when the view has a ``fetch:`` block; see
        :meth:`fetch_record_document`.

        ``in_panel`` is False for a type that the browser cannot show, which is
        offered as a download.  It comes from the file's name: no file is read
        here, because reading one in a cloud folder downloads it.

        ``use_localfile`` is set on a ``localpdf`` entry whose file is not a PDF.

        :return: List of ``kind``, ``n``, ``label``, ``exists``, ``in_panel`` dicts.
        """
        from referia.util.file_types import file_type, is_pdf_name

        self._warn_localdirectory_unsupported()
        entries: list[dict] = []
        orders: list[float] = []
        for kind in DOCUMENT_KINDS:
            for n, view in enumerate(self._interface_section(kind)):
                if not isinstance(view, dict):
                    continue
                path = self.get_record_document(kind, n)
                label = view.get("name") or (path.name if path is not None else kind)
                entry = {
                    "kind": kind,
                    "n": n,
                    "label": str(label),
                    "exists": bool(path is not None and path.is_file()),
                    "in_panel": path is None or file_type(path).in_panel,
                }
                if (
                    path is not None
                    and not entry["exists"]
                    and self._document_fetch_spec(kind, n) is not None
                ):
                    entry["fetch"] = True
                if kind == "localpdf" and entry["exists"] and not is_pdf_name(path):
                    entry["use_localfile"] = True
                    self._warn_localpdf_other_type(n, str(label))
                if "visible_if" in view:
                    entry["visible_if"] = view["visible_if"]
                if kind == "editpdf":
                    page_range = self._editpdf_page_range(view)
                    if page_range is not None:
                        entry["pages"] = page_range
                entries.append(entry)
                try:
                    orders.append(float(view.get("order", 0) or 0))
                except (TypeError, ValueError):
                    log.warning(
                        "Ignoring non-numeric order %r on %s[%s]",
                        view.get("order"), kind, n,
                    )
                    orders.append(0.0)
        ranked = sorted(range(len(entries)), key=lambda i: orders[i])
        return [entries[i] for i in ranked]

    def _warn_localdirectory_unsupported(self) -> None:
        """Log, once, that web pages do not show ``localdirectory`` entries."""
        if getattr(self, "_localdirectory_warned", False):
            return
        if self._interface_section("localdirectory"):
            self._localdirectory_warned = True
            log.warning("localdirectory is not supported on web pages; ignoring it.")

    def _warn_localpdf_other_type(self, n: int, label: str) -> None:
        """Log, once for each entry, that ``localpdf[n]`` is not a PDF."""
        warned = self.__dict__.setdefault("_localpdf_warned", set())
        if n in warned:
            return
        warned.add(n)
        log.warning(
            "localpdf[%s] (%s) names a file that is not a PDF. Use localfile for it: "
            "localpdf will stop showing it in a later release.",
            n, label,
        )

    def pdf_entry_columns(self) -> set[str]:
        """Columns whose value changes what the document panel shows.

        Covers each document view's ``field``, ``visible_if`` and, for ``editpdf``,
        the ``pages.first`` / ``pages.last`` range fields.
        """
        out: set[str] = set()
        for kind in DOCUMENT_KINDS:
            for view in self._interface_section(kind):
                if not isinstance(view, dict):
                    continue
                if isinstance(view.get("field"), str):
                    out.add(view["field"])
                condition = view.get("visible_if")
                if isinstance(condition, str):
                    out.add(condition)
                elif isinstance(condition, dict) and condition.get("field"):
                    out.add(str(condition["field"]))
                pages = view.get("pages")
                if kind == "editpdf" and isinstance(pages, dict):
                    for key in ("first", "last"):
                        if isinstance(pages.get(key), str):
                            out.add(pages[key])
        return out

    def get_record_document(self, kind: str, n: int):
        """Return the resolved path for entry *n* of *kind* (see ``DOCUMENT_KINDS``).

        :return: A :class:`~pathlib.Path` or ``None`` if missing or unresolvable.
        """
        from pathlib import Path

        views = self._interface_section(kind)
        if n < 0 or n >= len(views):
            return None
        view = views[n]
        if not isinstance(view, dict):
            return None
        try:
            if kind in LOCAL_FILE_KINDS:
                path = self._resolve_local_file(view)
            elif kind == "editpdf":
                path = self._resolve_editpdf_file(view)
            elif kind == "redactpdf":
                path = self._resolve_redactpdf_file(view)
            else:
                return None
        except Exception as exc:
            log.debug("Could not resolve %s[%s]: %s", kind, n, exc)
            return None
        return Path(path).expanduser() if path else None

    def _document_fetch_spec(self, kind: str, n: int) -> dict | None:
        """Return the ``fetch:`` compute entry of a ``localpdf`` view, if it has one."""
        if kind != "localpdf":
            return None
        views = self._interface_section(kind)
        if n < 0 or n >= len(views) or not isinstance(views[n], dict):
            return None
        spec = views[n].get("fetch")
        if not isinstance(spec, dict) or not spec.get("function"):
            return None
        return spec

    def fetch_record_document(self, kind: str, n: int) -> tuple[bool, str]:
        """Put the current record's document *n* on disk, if it is not there.

        Runs the view's ``fetch:`` block, a compute entry such as::

            localpdf:
              - field: pdf_file
                directory: files/pdf
                fetch:
                  function: fetch_pdf
                  row_args: {url: pdf_url, pdf_file: pdf_file}

        The function saves the file at the path the view shows. Nothing is
        written to the record, so opening a document leaves no unsaved change;
        text the function returns is used only as the reason for a failure.

        :return: Whether the file is now on disk, and the reason if it is not.
        """
        import os

        path = self.get_record_document(kind, n)
        if path is None:
            return False, "the record names no file"
        if path.is_file():
            return True, ""
        spec = self._document_fetch_spec(kind, n)
        if spec is None:
            return False, "the file is not on disk"
        compute = self._data._compute
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            # refresh: without it a filled output column would skip the call.
            plan = compute.plan(self._data, {**spec, "refresh": True})
            outcome = compute.call(plan)
        finally:
            os.chdir(_orig)
        if not outcome.ok:
            raise outcome.error
        if path.is_file():
            return True, ""
        value = outcome.value
        if isinstance(value, dict):
            value = list(value.values())
        if isinstance(value, (list, tuple)):
            value = "; ".join(v for v in value if isinstance(v, str) and v)
        return False, value if isinstance(value, str) else ""

    def allowed_roots_for_document(self, kind: str, n: int) -> list:
        """Directories that entry *n* of *kind* may legally serve from."""
        from pathlib import Path

        roots = [Path(self._directory).resolve()]
        views = self._interface_section(kind)
        if n < 0 or n >= len(views) or not isinstance(views[n], dict):
            return roots
        view = views[n]
        for key in ("directory", "sourcedirectory", "storedirectory"):
            raw = view.get(key)
            if not raw:
                continue
            try:
                roots.append(self._resolve_config_relative_dir(raw))
            except OSError:
                continue
        return roots

    def has_plotly_viewer(self) -> bool:
        """True when any ``viewer:`` entry is a ``PlotlyFigure`` (CIP-0011)."""
        from referia.assess.viewer_bindings import viewer_entry_type

        from referia.web.render import iter_spec_leaves

        return any(
            viewer_entry_type(spec) == "PlotlyFigure"
            for spec in iter_spec_leaves(self.get_viewer_specs())
        )

    def render_viewer_html(
        self, viewer_spec: dict, *, viewer_index: int = 0
    ) -> str:
        """Evaluate *viewer_spec* against the current record and return HTML.

        Liquid / Markdown entries use ``view_to_value()`` then ``render_viewer()``.
        Interactive types (``PlotlyFigure``, ``StaticImage``) skip Liquid and
        load structured field data (CIP-0011).

        Under ``display.layout: inline_list``, injects Liquid local ``rows``
        (filtered+sorted tall working set) only when the template mentions
        ``rows`` inside a Liquid tag, so templates can
        ``{% for row in rows %}``.

        :param viewer_spec: A viewer spec dict (``liquid``, ``display``, etc.).
        :param viewer_index: Position among viewer entries (stable DOM id).
        :return: Rendered HTML string (empty string on evaluation failure).
        """
        from referia.assess.viewer_bindings import is_interactive_viewer_type
        from referia.web.render import render_viewer as _render_viewer_html

        if is_interactive_viewer_type(viewer_spec):
            return self._render_interactive_viewer_html(
                viewer_spec, viewer_index=viewer_index
            )

        local: dict[str, Any] = {}
        try:
            if (
                self.get_display_layout() == "inline_list"
                and _liquid_mentions_rows(viewer_spec)
            ):
                cached = getattr(self, "_liquid_rows_cache", None)
                if cached is None:
                    cached = self.get_rows()
                    self._liquid_rows_cache = cached
                local["rows"] = cached
        except ValueError:
            raise
        except Exception as exc:
            log.debug("Could not build rows for viewer: %s", exc)
            local["rows"] = []

        try:
            content = self._data.view_to_value(viewer_spec, local=local) or ""
        except Exception as exc:
            log.debug("Could not evaluate viewer spec %r: %s", viewer_spec, exc)
            content = ""
        return _render_viewer_html(
            viewer_spec,
            content,
            viewer_index=viewer_index,
            data=self._viewer_visibility_data(),
        )

    def _render_interactive_viewer_html(
        self, viewer_spec: dict, *, viewer_index: int = 0
    ) -> str:
        """Render PlotlyFigure / StaticImage / viewer-chrome widgets."""
        from referia.assess.viewer_bindings import (
            highlight_binding,
            is_viewer_chrome_type,
            parse_figure_spec,
            resolve_figure_payload,
            viewer_entry_type,
        )
        from referia.web.render import render_viewer as _render_viewer_html
        from referia.web.render import render_widget as _render_widget_html

        vtype = viewer_entry_type(viewer_spec)
        field = viewer_spec.get("field")
        highlight_value = None
        hl = highlight_binding(viewer_spec)
        if hl:
            try:
                highlight_value = self.get_value(hl["from_field"])
            except Exception:
                highlight_value = None

        if is_viewer_chrome_type(viewer_spec):
            data: dict = {}
            try:
                data = dict(self.get_row_data() or {})
            except Exception:
                data = {}
            for col in list(data.keys()):
                try:
                    data[col] = self.get_value(col)
                except Exception:
                    pass
            if field and field not in data:
                try:
                    data[str(field)] = self.get_value(str(field))
                except Exception:
                    data[str(field)] = None
            chrome_args = viewer_spec.get("args") or {}
            for dep in (
                chrome_args.get("options_field"),
                chrome_args.get("options_labels_field"),
            ):
                if dep and dep not in data:
                    try:
                        data[str(dep)] = self.get_value(str(dep))
                    except Exception:
                        data[str(dep)] = None
            val = data.get(field) if field else None
            inner = _render_widget_html(viewer_spec, val, data)
            from referia.web.render import _visibility_style

            vis = _visibility_style(viewer_spec, data)
            return (
                f'<div class="viewer viewer-chrome"{vis} '
                f'id="viewer-chrome-{viewer_index}">{inner}</div>'
            )

        if vtype == "PlotlyFigure":
            raw = resolve_figure_payload(self.get_value, viewer_spec)
            figure = parse_figure_spec(raw)
            return _render_viewer_html(
                viewer_spec,
                "",
                figure=figure,
                highlight_value=highlight_value,
                viewer_index=viewer_index,
                data=self._viewer_visibility_data(),
            )

        # StaticImage: field value or liquid-evaluated URL/path
        content = ""
        if field:
            try:
                val = self.get_value(str(field))
                content = "" if val is None else str(val)
            except Exception as exc:
                log.debug("StaticImage field %r: %s", field, exc)
        elif any(k in viewer_spec for k in ("liquid", "display", "join", "tally")):
            try:
                content = self._data.view_to_value(viewer_spec) or ""
            except Exception as exc:
                log.debug("StaticImage liquid: %s", exc)
        return _render_viewer_html(
            viewer_spec,
            content,
            viewer_index=viewer_index,
            data=self._viewer_visibility_data(),
        )

    def _viewer_visibility_data(self) -> dict:
        """Current row for ``visible_if`` on ``viewer:`` entries."""
        try:
            return dict(self.get_row_data() or {})
        except Exception:
            return {}

    def _viewer_raw(self) -> list:
        viewer = self._interface.get("viewer", []) or []
        return viewer if isinstance(viewer, list) else [viewer]

    def _review_raw(self) -> list:
        review = self._interface.get("review", []) or []
        return review if isinstance(review, list) else [review]

    def _register_review_computes(self) -> None:
        """Copy ``type: precompute`` / ``postcompute`` specs onto the data object.

        Mirrors Jupyter :func:`~referia.assess.review.extract_review` so
        soft-fill and PDF extract run when the active index changes.
        """
        self._register_stage_values()
        self._data._precompute = []
        self._data._postcompute = []
        self._collect_review_computes(self._review_raw())

    def _log_compute_warnings(self, user_file: str) -> None:
        """Log computes that are in the wrong place, as ``referia check`` does.

        A fault in the check is logged too, and never stops the review opening.
        """
        from referia.config.compute_rules import compute_warnings, engine_effects

        try:
            found = compute_warnings(
                self._interface,
                functions=engine_effects(self._data.compute),
                profile=self._operator_compute_profile,
            )
        except Exception as exc:
            log.warning("%s: could not check the computes: %s", user_file, exc)
            return
        for message in found:
            log.warning("%s: %s", user_file, message)

    def _collect_review_computes(self, entries: list) -> None:
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            entry_type = entry.get("type")
            if entry_type == "precompute":
                specs = entry.get("specifications", [])
                if isinstance(specs, list):
                    self._data._precompute.extend(specs)
                elif specs:
                    self._data._precompute.append(specs)
            elif entry_type == "postcompute":
                specs = entry.get("specifications", [])
                if isinstance(specs, list):
                    self._data._postcompute.extend(specs)
                elif specs:
                    self._data._postcompute.append(specs)
            elif entry_type in _CLUSTER_TYPES:
                sub = entry.get(
                    "entries",
                    entry.get("children", entry.get("specifications", [])),
                )
                if isinstance(sub, list):
                    self._collect_review_computes(sub)

    def _compute_field_names(self, specs: list) -> list[str]:
        names: list[str] = []
        for spec in specs or []:
            if not isinstance(spec, dict):
                continue
            fields = spec.get("field")
            if fields is None:
                continue
            if isinstance(fields, list):
                names.extend(str(f) for f in fields if f and f != "_")
            elif fields and fields != "_":
                names.append(str(fields))
        return names

    def _ensure_compute_target_columns(self) -> None:
        """Create missing cache columns for precompute / top-level compute fields.

        ``set_value_column`` refuses unknown columns; soft-fill into a new
        object field (e.g. ``applicant`` from ``extract_form_fields``) needs
        the column to exist first.
        """
        specs: list = list(getattr(self._data, "_precompute", []) or [])
        specs.extend(getattr(self._data, "_postcompute", []) or [])
        if "compute" in self._interface:
            top = self._interface["compute"]
            if isinstance(top, list):
                specs.extend(top)
            elif isinstance(top, dict):
                specs.append(top)

        added = False
        for col in self._compute_field_names(specs):
            if col in self._data.columns:
                continue
            # Prefer __setitem__ (cache path). referia.add_column requires
            # series/scores and fails when only input/output are present.
            self._data[col] = None
            added = True
        if (
            added
            and hasattr(self._data, "_augment_column_names")
            and "cache" in getattr(self._data, "_d", {})
        ):
            self._data._augment_column_names(self._data._d["cache"])

    def _run_review_precompute(self) -> None:
        """Run ``review: type: precompute`` with cwd on the review directory.

        ``CustomDataFrame.set_index`` only calls ``compute_pre`` when the
        active index changes. After ``from_flow`` the first row is often
        already selected, so boot / reload would otherwise skip seed naming
        and soft-fill. Idempotent precomputes (e.g. ensure_seed_names) make
        a second run cheap when ``set_index`` already ran them.
        """
        import os

        if not getattr(self._data, "_precompute", None):
            return
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            with self._noting_compute_failures():
                self._data.compute_pre()
        finally:
            os.chdir(_orig)

    def _run_interface_compute(self, entries: list[dict] | None = None) -> None:
        """Run top-level ``compute:`` for the current index (cwd = review dir).

        With *entries*, run only those. The record then does not count as opened.
        """
        import os

        if "compute" not in self._interface:
            return
        if entries is None:
            # Set first, so that a compute that fails is tried once for each opening.
            self._computed_index = self.get_index()
        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            with self._noting_compute_failures():
                self._data._compute.run(
                    self._data,
                    {"compute": self._interface["compute"] if entries is None else entries},
                )
        except Exception as exc:
            exc.add_note(f"in the top-level compute for record {self.get_index()!r}")
            raise
        finally:
            os.chdir(_orig)

    def run_compute_on_open(self) -> None:
        """Run top-level ``compute:`` if the current record has just been opened.

        The web app calls this for the record that a page is about to show.
        ``set_index`` does not, because lists, filters and saves also use it to
        visit records that nobody has opened. Drawing the same record again runs
        nothing. An ``inline_list`` has already run every record at load.
        """
        if "compute" not in self._interface or self.get_display_layout() == "inline_list":
            return
        index = self.get_index()
        if index is None or index == getattr(self, "_computed_index", None):
            return
        self._liquid_rows_cache = None
        self._run_interface_compute()
        self._sync_candidate_store_status()

    def run_compute_for_records(self, indices: list, entries: list[dict]) -> dict:
        """Run these top-level *entries* for each of *indices*, as a run does.

        Pre-computes are not run, because nobody is opening the records. Restores
        the active index, and returns the exception of each record that failed.
        """
        failed: dict = {}
        current = self.get_index()
        with self._review_hooks_suspended():
            try:
                for idx in indices:
                    try:
                        self.set_index(idx)
                        self._run_interface_compute(entries)
                    except Exception as exc:
                        log.error("Top-level compute failed at index=%r", idx, exc_info=exc)
                        # The traceback would keep this stage's table in memory.
                        failed[idx] = exc.with_traceback(None)
            finally:
                if current is not None:
                    self.set_index(current)
                self._liquid_rows_cache = None
        return failed

    def _run_interface_compute_all_rows(self) -> None:
        """Run top-level ``compute:`` on every row for ``inline_list`` layouts.

        Side-by-side review computes on index change; an inline list shows
        every row without selecting it, so soft-fill would otherwise only
        reach the boot row. Restores the active index afterwards.
        """
        if "compute" not in self._interface:
            return
        if self.get_display_layout() != "inline_list":
            return
        current = self.get_index()
        for idx in list(self._data.index):
            if idx == current:
                continue
            self.set_index(idx)
            self._run_interface_compute()
        if current is not None:
            self.set_index(current)

    def _interface_section(self, key: str) -> list:
        try:
            section = self._interface[key] if key in self._interface else []
        except Exception:
            section = []
        if not section:
            return []
        return section if isinstance(section, list) else [section]

    def _extract_file_value(self, view: dict):
        from referia.util.misc import renderable, tallyable

        if renderable(view):
            return self._data.view_to_value(view)
        if tallyable(view):
            return self._data.tally_to_value(view)
        if "field" in view:
            return self.get_value(view["field"])
        if "file" in view:
            return view["file"]
        return None

    def _extract_url_term(self, view: dict, renderable, tallyable) -> str:
        if "field" in view:
            val = self.get_value(view["field"])
            if isinstance(val, str):
                return val
        if renderable(view):
            return str(self._data.view_to_value(view) or "")
        if tallyable(view):
            return str(self._data.tally_to_value(view) or "")
        return ""

    def _resolve_config_relative_dir(self, raw: str | None):
        """Resolve a YAML directory against the config directory, not process cwd.

        Relative values such as ``../files`` are joined to ``self._directory``.
        Absolute paths and ``$HOME`` / env-expanded paths are left as absolute.
        An empty value means the config directory itself.
        """
        import os
        from pathlib import Path

        base = Path(self._directory)
        text = os.path.expandvars(str(raw or "")).strip()
        if not text:
            return base.resolve()
        directory = Path(text).expanduser()
        if not directory.is_absolute():
            directory = base / directory
        return directory.resolve()

    def _resolve_local_file(self, view: dict):
        from pathlib import Path

        val = self._extract_file_value(view)
        if not isinstance(val, str) or not val:
            return None
        return self._resolve_config_relative_dir(view.get("directory")) / Path(val)

    def _editpdf_page_range(self, view: dict):
        """Return ``(first, last)`` from the view's ``pages`` fields, or None when unset."""
        from referia.util.misc import notempty

        pages = view.get("pages")
        if not isinstance(pages, dict) or "first" not in pages or "last" not in pages:
            return None
        try:
            first = self.get_value(pages["first"])
            last = self.get_value(pages["last"])
            if not (notempty(first) and notempty(last)):
                return None
            return int(first), int(last)
        except (KeyError, TypeError, ValueError):
            return None

    def _edit_pdf_is_stale(self, dest, view: dict) -> bool:
        """True when *dest* does not hold the page count the view's range asks for."""
        page_range = self._editpdf_page_range(view)
        if page_range is None:
            return False
        first, last = page_range
        try:
            count = _pdf_page_count(dest)
        except Exception as exc:
            log.debug("Could not count pages in %s: %s", dest, exc)
            return False
        return count != abs(last - first) + 1

    def _resolve_editpdf_file(self, view: dict):
        """Serve the page-range extract (rebuilt when stale), else the annotated copy, else the source."""
        from pathlib import Path

        from referia.util.files import to_valid_file
        from referia.util.misc import renderable

        val = self._extract_file_value(view)
        if not isinstance(val, str) or not val:
            return None
        source_dir = self._resolve_config_relative_dir(view.get("sourcedirectory"))
        store_raw = view.get("storedirectory")
        store_dir = (
            self._resolve_config_relative_dir(store_raw) if store_raw else None
        )
        orig = source_dir / Path(val)
        if "name" in view:
            stub = str(view["name"]) + ".pdf"
        elif renderable(view):
            stub = self._data.view_to_tmpname(view) + ".pdf"
        else:
            stub = orig.name
        index = self.get_index()
        dest_name = to_valid_file(str(index)) + "_" + to_valid_file(stub)
        dest = (store_dir / dest_name) if store_dir is not None else None
        if dest is not None and dest.is_file() and not self._edit_pdf_is_stale(dest, view):
            return dest
        if dest is not None and self._editpdf_page_range(view) is not None and orig.is_file():
            # A page-range view must not fall back to the whole source PDF.
            try:
                return self._prepare_edit_pdf(view)
            except Exception as exc:
                log.warning(f"Could not extract pages for editpdf {view.get('name')!r}: {exc}")
        return orig

    def _redactpdf_dest(self, view: dict):
        """Destination path for a ``redactpdf`` entry (may not exist yet)."""
        from pathlib import Path

        from referia.util.files import to_valid_file
        from referia.util.misc import renderable

        val = self._extract_file_value(view)
        if not isinstance(val, str) or not val:
            return None
        if "storedirectory" not in view or "sourcedirectory" not in view:
            raise ValueError(
                "redactpdf entry requires sourcedirectory and storedirectory"
            )
        source_dir = self._resolve_config_relative_dir(view.get("sourcedirectory"))
        store_dir = self._resolve_config_relative_dir(view.get("storedirectory"))
        orig = source_dir / Path(val)
        if "name" in view:
            stub = str(view["name"]) + ".pdf"
        elif renderable(view):
            stub = self._data.view_to_tmpname(view) + ".pdf"
        else:
            stub = f"redacted_{orig.name}"
        index = self.get_index()
        dest_name = to_valid_file(str(index)) + "_" + to_valid_file(stub)
        return store_dir / dest_name, orig

    @staticmethod
    def _redactpdf_auto_prepare(view: dict) -> bool:
        """Whether ``redactpdf`` should prepare on resolve when the view is missing.

        Opt-in via ``auto: true`` or ``prepare: auto`` / ``on_resolve``. Without
        this flag, the document panel **Prepare redacted view** button remains
        the only path (Phase A). Soft-fill terms first (Phase B precompute), then
        auto-prepare builds the store copy before the reviewer reads.
        """
        auto = view.get("auto", False)
        if auto in (True, "true", "yes", 1, "auto", "on_resolve"):
            return True
        prepare = view.get("prepare")
        return prepare in (True, "auto", "on_resolve")

    def _resolve_redactpdf_file(self, view: dict):
        """Return the redacted view copy when prepared; otherwise ``None``.

        Unlike ``editpdf``, we never fall back to the source — serving the
        unredacted paper under a redactpdf slot would defeat the purpose.

        When ``auto`` / ``prepare: auto`` is set and terms are present, missing
        store copies are built via :meth:`ensure_redact_pdf` on resolve.
        """
        dest_orig = self._redactpdf_dest(view)
        if dest_orig is None:
            return None
        dest, _orig = dest_orig
        if dest.is_file():
            return dest
        if not self._redactpdf_auto_prepare(view):
            return None
        if not self._redact_terms_from_view(view):
            return None
        views = self._interface_section("redactpdf")
        n = None
        for i, candidate in enumerate(views):
            if not isinstance(candidate, dict):
                continue
            try:
                if self._redactpdf_dest(candidate) == dest_orig:
                    n = i
                    break
            except Exception:
                continue
        if n is None:
            return None
        try:
            prepared, _result = self.ensure_redact_pdf(n)
            return prepared
        except Exception as exc:
            log.debug("auto redactpdf prepare failed for index %s: %s", n, exc)
            return None

    def _redact_terms_from_view(self, view: dict) -> list:
        """Build RedactTerms from ``terms_field``, ``terms``, or liquid."""
        from referia.util.misc import renderable

        raw_terms: list = []
        if "terms_field" in view:
            cell = self.get_value(view["terms_field"])
            if cell is not None and str(cell).strip():
                raw_terms.extend(
                    p.strip()
                    for p in str(cell).replace("|", ";").split(";")
                    if p.strip()
                )
        if "terms" in view:
            configured = view["terms"]
            if isinstance(configured, str):
                raw_terms.extend(
                    p.strip()
                    for p in configured.replace("|", ";").split(";")
                    if p.strip()
                )
            elif isinstance(configured, list):
                raw_terms.extend(configured)
        if renderable(view) and "terms_field" not in view and "terms" not in view:
            # Allow liquid-only term lists via the usual renderable keys.
            rendered = self._data.view_to_value(view)
            if isinstance(rendered, str) and rendered.strip():
                raw_terms.extend(
                    p.strip()
                    for p in rendered.replace("|", ";").split(";")
                    if p.strip()
                )

        terms: list = []
        for item in raw_terms:
            if isinstance(item, dict) and item.get("value"):
                terms.append(item)
            elif isinstance(item, str) and item.strip():
                terms.append(
                    {
                        "value": item.strip(),
                        "kind": "name",
                        "match": "whole_word",
                        "source": "manual",
                    }
                )
        return terms

    def ensure_redact_pdf(self, n: int):
        """Apply ``redactpdf[n]`` into ``storedirectory`` via lynguine ``redact_pdf``.

        Source under ``sourcedirectory`` is never modified. Returns
        ``(dest_path, result_dict)`` where ``result_dict`` carries match counts
        and warnings from lynguine.
        """
        import os
        from pathlib import Path

        views = self._interface_section("redactpdf")
        if n < 0 or n >= len(views) or not isinstance(views[n], dict):
            raise IndexError(f"No redactpdf entry at index {n}")
        view = views[n]
        dest_orig = self._redactpdf_dest(view)
        if dest_orig is None:
            raise FileNotFoundError(f"No file value for redactpdf[{n}]")
        dest, orig = dest_orig
        if not orig.is_file():
            raise FileNotFoundError(f"Source PDF not found: {orig}")

        terms = self._redact_terms_from_view(view)
        max_pages = view.get("max_pages")
        pages = view.get("pages")

        try:
            from lynguine.access.documents import redact_pdf
        except ImportError as exc:
            raise ImportError(
                "lynguine.access.documents.redact_pdf is required for redactpdf "
                "(CIP-001A). Install a lynguine build that includes it."
            ) from exc

        _orig_cwd = os.getcwd()
        try:
            os.chdir(self._directory)
            dest.parent.mkdir(parents=True, exist_ok=True)
            kwargs: dict[str, Any] = {}
            if max_pages is not None:
                kwargs["max_pages"] = int(max_pages)
            if pages is not None:
                kwargs["pages"] = pages
            # Always (re)build so term edits take effect; source stays untouched.
            result = redact_pdf(orig, dest, terms, **kwargs)
        finally:
            os.chdir(_orig_cwd)

        if not dest.is_file():
            raise FileNotFoundError(f"Could not create redacted PDF at {dest}")
        return dest.resolve(), result

    def _flatten_entries(
        self, entries: list, out: list, *, preserve_sections: bool = False
    ) -> None:
        """Recursively expand nested review/viewer cluster entries.

        :param entries: List of widget or cluster dicts.
        :param out: Accumulator list that receives leaf widgets (and, when
            *preserve_sections* is True, nested ``Section`` nodes).
        :param preserve_sections: Keep ``type: Section`` as a tree node with
            expanded ``entries`` instead of flattening its children.
        """
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            entry_type = entry.get("type", "")
            if (
                preserve_sections
                and entry_type in _PRESERVE_CLUSTER_TYPES
            ):
                sub = entry.get("entries", entry.get("children", []))
                children: list = []
                if isinstance(sub, list):
                    self._flatten_entries(
                        sub, children, preserve_sections=preserve_sections
                    )
                node = dict(entry)
                node["entries"] = children
                node.pop("children", None)
                out.append(node)
                continue
            # Soft-fill / compute clusters are registered separately
            # (_register_review_computes). Expanding them here would inject
            # compute dicts (field + function, no widget type) into the form
            # and steal OOB refreshes from real widgets of the same field
            # (e.g. Email Comment Textarea with visible_if).
            if entry_type in {"precompute", "postcompute"}:
                continue
            if entry_type in _CLUSTER_TYPES:
                sub = entry.get(
                    "entries",
                    entry.get("children", entry.get("specifications", [])),
                )
                if isinstance(sub, list):
                    self._flatten_entries(
                        sub, out, preserve_sections=preserve_sections
                    )
            else:
                out.append(entry)

    # ------------------------------------------------------------------
    # Widget dependency tracking
    # ------------------------------------------------------------------

    def affected_widgets(self, column: str) -> set[str]:
        """Return column names that may need refreshing after *column* changes.

        Returns only widgets that actually depend on *column*:

        * fields whose ``visible_if`` references *column*
        * combinator output fields that are shown as widgets (recomputed in
          :meth:`_value_updated`)

        Independent textareas/sliders are **not** returned.  Rebuilding the
        whole form on every blur destroyed the control the user had just
        focused (CoE 2026-10-18).  A fuller dependency graph (Liquid viewers,
        cross-field computes) can extend this later without reverting to
        “refresh everything”.

        :param column: The column that was just updated.
        :return: Set of column names to refresh (may be empty).
        """
        out: set[str] = set()
        widget_fields = {
            spec["field"]
            for spec in self.get_widget_specs()
            if "field" in spec
        }
        for spec in self.get_widget_specs():
            field = spec.get("field")
            if not field or field == column:
                continue
            if _visible_if_depends_on(spec.get("visible_if"), column):
                out.add(field)
            args = spec.get("args") or {}
            refresh_if = args.get("refresh_if") if isinstance(args, dict) else None
            if refresh_if and str(refresh_if) == column:
                out.add(field)
        for view in self._interface.get("combinator") or []:
            if not isinstance(view, dict):
                continue
            cfield = view.get("field")
            if cfield and cfield in widget_fields and cfield != column:
                out.add(cfield)
        return out

    # ------------------------------------------------------------------
    # Internal on-change logic (mirrors Reviewer.value_updated without widgets)
    # ------------------------------------------------------------------

    def run_populate(self, compute_interface: dict) -> None:
        """Run an on-demand compute as triggered by a PopulateButton.

        Mirrors the Jupyter PopulateButton.on_click behaviour::

            self._parent._data._compute.run(
                self._parent._data, {"compute": args["compute"]}
            )

        File paths in compute functions may be relative; chdir to the review
        directory so they resolve correctly.

        :param compute_interface: Dict of the form ``{"compute": <spec>}`` as
            constructed from the PopulateButton's ``args.compute`` entry.
        """
        import os

        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            self._data._compute.run(self._data, compute_interface)
        finally:
            os.chdir(_orig)
            self._forget_store_status()
        self._sync_candidate_store_status()

    def run_populate_batch(
        self, indices: list, compute_interface: dict, concurrency: int = 1
    ) -> dict:
        """Run a populate compute over *indices*, pooling server-bound calls (CIP-002B).

        Each compute entry runs across the whole batch before the next entry,
        so entry *k + 1* sees the columns entry *k* wrote. Within an entry,
        rows are planned serially; plans that lynguine marks ``parallel_safe``
        are called in a thread pool of at most *concurrency* workers, and all
        writes happen serially in index order. Other entries (compute context,
        ``function_args``, effects outside ``external`` / ``read-io``) run
        plan → call → apply row by row, exactly as :meth:`run_populate`.

        A row whose plan, call or write raises is recorded and skips the
        remaining entries; the other rows carry on.

        :param indices: Row indices to populate, in order.
        :param compute_interface: ``{"compute": <spec or list of specs>}``.
        :param concurrency: Maximum worker threads; ``1`` runs everything serially.
        :return: Mapping from each failed index to its exception.
        """
        import os
        from concurrent.futures import ThreadPoolExecutor

        entries = compute_interface.get("compute") or []
        if not isinstance(entries, list):
            entries = [entries]
        compute = self._data._compute
        compute.on_error_notices = []
        failed: dict = {}

        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            for entry in entries:
                pooled = []
                for idx in indices:
                    if idx in failed:
                        continue
                    try:
                        self._data.set_index(idx)
                        plan = compute.plan(self._data, entry)
                        if plan is None:
                            continue
                        if concurrency > 1 and plan.parallel_safe:
                            pooled.append(plan)
                        else:
                            compute.apply(self._data, plan, compute.call(plan))
                    except Exception as exc:
                        failed[idx] = exc
                if not pooled:
                    continue
                workers = min(concurrency, len(pooled))
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    try:
                        outcomes = list(pool.map(compute.call, pooled))
                    except KeyboardInterrupt:
                        # A stop (SIGTERM is raised as KeyboardInterrupt) must not run queued calls.
                        pool.shutdown(wait=False, cancel_futures=True)
                        raise
                for plan, outcome in zip(pooled, outcomes):
                    try:
                        compute.apply(self._data, plan, outcome)
                    except Exception as exc:
                        failed[plan.index] = exc
        finally:
            os.chdir(_orig)
            self._forget_store_status()
        self._sync_candidate_store_status()
        return failed

    # ------------------------------------------------------------------
    # Document generation (CIP-000B remaining work)
    # ------------------------------------------------------------------

    @property
    def _system(self):
        """Lazily construct a :class:`~referia.system.Sys` for document I/O."""
        if not hasattr(self, "_system_instance") or self._system_instance is None:
            from referia.system import Sys

            self._system_instance = Sys(self._interface)
        return self._system_instance

    def list_document_entries(self, section: str = "documents") -> list[dict]:
        """Describe ``documents:`` / ``summary_documents:`` action buttons.

        :param section: Interface key, ``\"documents\"`` or
            ``\"summary_documents\"``.
        :return: List of ``n``, ``type``, ``label``, ``summary``, ``section``.
        """
        from referia.util.misc import document_action_label

        summary = section == "summary_documents"
        entries: list[dict] = []
        for n, doc in enumerate(self._interface_section(section)):
            if not _is_document_action(doc):
                continue
            dtype = str(doc["type"])
            entry = {
                "n": n,
                "type": dtype,
                "label": document_action_label(doc, summary=summary),
                "summary": summary,
                "section": section,
            }
            if "visible_if" in doc:
                entry["visible_if"] = doc["visible_if"]
            entries.append(entry)
        return entries

    def template_to_value(self, template: dict) -> str:
        """Render a document template field against the current record.

        Mirrors :meth:`referia.assess.review.Reviewer.template_to_value` without
        widgets.  ``use: review`` / ``use: scorer`` synthesise markdown from
        current review field values instead of ``WidgetCluster.to_markdown()``.
        """
        if not isinstance(template, dict):
            return str(template or "")
        if "use" in template:
            use = template["use"]
            if use == "viewer":
                viewer = self._interface.get("viewer", []) or []
                if not isinstance(viewer, list):
                    viewer = [viewer]
                parts = []
                for view in viewer:
                    try:
                        parts.append(str(self._data.view_to_value(view) or ""))
                    except Exception as exc:
                        log.debug("viewer template failed: %s", exc)
                return "\n\n".join(parts)
            if use in {"scorer", "review"}:
                return self._review_fields_markdown()
        return str(self._data.view_to_value(template) or "")

    def _review_fields_markdown(self) -> str:
        """Best-effort markdown of review fields when widgets are unavailable."""
        lines: list[str] = []
        for spec in self.get_review_specs():
            field = spec.get("field")
            if not field:
                continue
            label = (
                spec.get("args", {}).get("description")
                or spec.get("description")
                or field
            )
            val = self.get_value(field)
            if val is None or (isinstance(val, float) and pd.isna(val)):
                val = ""
            lines.append(f"### {label}\n\n{val}\n")
        return "\n".join(lines)

    def generate_document(self, n: int, *, summary: bool = False) -> dict:
        """Generate ``documents[n]`` (or ``summary_documents[n]``) and return status.

        :return: Dict with ``type``, ``path`` (filesystem path or ``None``),
            ``href`` (``/document/...`` download when under the review dir),
            and ``status`` (``created`` / ``drafted``).
        """
        section = "summary_documents" if summary else "documents"
        docs = self._interface_section(section)
        if n < 0 or n >= len(docs) or not isinstance(docs[n], dict):
            raise IndexError(f"No document at {section}[{n}]")
        return self.create_document(docs[n], summary=summary)

    def create_document(self, document: dict, summary: bool = False) -> dict:
        """Generate one document spec without opening it in a desktop app.

        Ports :meth:`referia.assess.review.Reviewer.create_document` for the web
        backend: writes files via ``lynguine.access.io`` and returns a download
        path instead of calling :meth:`~referia.system.Sys.open_localfile`.
        """
        import os
        from pathlib import Path

        from lynguine.access import io as access_io

        if not isinstance(document, dict) or "type" not in document:
            raise ValueError("document must be a dict with a type key")

        args = self._document_template_args(document, summary=summary)
        doctype = document["type"]
        result: dict[str, Any] = {
            "type": doctype,
            "path": None,
            "href": None,
            "status": "created",
        }

        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            if doctype == "email":
                self._system.create_email(document, **args)
                result["status"] = "drafted"
                return result

            data, filename, content = self._system.create_document_content(
                document, **args
            )
            writers = {
                "docx": access_io.write_docx_file,
                "markdown": access_io.write_markdown_file,
                "letter": access_io.write_letter_file,
                "formlink": access_io.write_formlink,
            }
            writer = writers.get(doctype)
            if writer is None:
                # Unknown / excel etc.: use Sys but suppress desktop open.
                _open = self._system.open_localfile
                self._system.open_localfile = lambda *_a, **_k: None  # type: ignore[method-assign]
                try:
                    self._system.create_document(document, **args)
                finally:
                    self._system.open_localfile = _open  # type: ignore[method-assign]
                filename = args.get("filename") or filename
            else:
                writer(data=data, filename=filename, content=content)

            if filename:
                path = Path(filename).expanduser()
                if not path.is_absolute():
                    path = Path(self._directory) / path
                result["path"] = str(path.resolve())
                result["href"] = self.document_download_href(path)
            return result
        finally:
            os.chdir(_orig)

    def _document_template_args(self, document: dict, *, summary: bool) -> dict:
        """Resolve Liquid / view template fields on a document spec."""
        args: dict[str, Any] = {}
        template_keys = ("tally", "display", "list", "join", "liquid", "use")
        for field, value in document.items():
            if field == "type":
                continue
            args[field] = value
            if value is None or not isinstance(value, dict):
                continue
            if not any(k in value for k in template_keys):
                continue
            if summary and field in {"content", "body"}:
                current = self.get_index()
                parts: list[str] = []
                # Honour session filters/sort (inline_list working set).
                try:
                    indices = self.working_indices()
                except Exception:
                    indices = self.index_list()
                for idx in indices:
                    self.set_index(idx)
                    parts.append(self.template_to_value(value))
                    parts.append("\n\n")
                args[field] = "".join(parts)
                if current is not None:
                    self.set_index(current)
            else:
                args[field] = self.template_to_value(value)

        if "body" in args:
            if "content" in args:
                log.warning("Contents field being overwritten by body in create_document")
            args["content"] = args["body"]
        if "header" in args:
            args["content"] = args["header"] + "\n\n" + args.get("content", "")
            del args["header"]
        if "footer" in args:
            args["content"] = args.get("content", "") + "\n\n" + args["footer"]
            del args["footer"]
        return args

    def document_download_href(self, path) -> str | None:
        """Return a ``/document/...`` href if *path* is under the review directory."""
        from pathlib import Path

        try:
            resolved = Path(path).expanduser().resolve()
            rel = resolved.relative_to(Path(self._directory).resolve())
        except (OSError, ValueError, TypeError):
            return None
        return f"/document/{rel.as_posix()}"

    def ensure_edit_pdf(self, n: int):
        """Copy/extract ``editpdf[n]`` into ``storedirectory`` and return its Path.

        Mirrors the non-open part of :meth:`referia.system.Sys.edit_files` so
        the web UI can offer a download instead of launching Preview.
        """
        views = self._interface_section("editpdf")
        if n < 0 or n >= len(views) or not isinstance(views[n], dict):
            raise IndexError(f"No editpdf entry at index {n}")
        return self._prepare_edit_pdf(views[n])

    def _prepare_edit_pdf(self, view: dict):
        """Copy/extract one ``editpdf`` *view* into its ``storedirectory``."""
        import os
        from pathlib import Path

        from referia.util.files import to_valid_file
        from referia.util.misc import renderable

        val = self._extract_file_value(view)
        if not isinstance(val, str) or not val:
            raise FileNotFoundError(f"No file value for editpdf {view.get('name')!r}")
        if "storedirectory" not in view or "sourcedirectory" not in view:
            raise ValueError("editpdf entry requires sourcedirectory and storedirectory")

        source_dir = self._resolve_config_relative_dir(view.get("sourcedirectory"))
        store_dir = self._resolve_config_relative_dir(view.get("storedirectory"))
        orig = source_dir / Path(val)
        if "name" in view:
            stub = str(view["name"]) + ".pdf"
        elif renderable(view):
            stub = self._data.view_to_tmpname(view) + ".pdf"
        else:
            stub = orig.name
        index = self.get_index()
        dest_name = to_valid_file(str(index)) + "_" + to_valid_file(stub)
        dest = store_dir / dest_name

        _orig = os.getcwd()
        try:
            os.chdir(self._directory)
            store_dir.mkdir(parents=True, exist_ok=True)
            if not dest.is_file() or self._edit_pdf_is_stale(dest, view):
                # Build beside dest so a failed rebuild keeps the existing copy.
                staging = dest.with_name(dest.stem + ".partial.pdf")
                staging.unlink(missing_ok=True)
                self._system.copy_file(str(orig), str(staging), view, self._data)
                if staging.is_file():
                    os.replace(staging, dest)
                elif dest.is_file():
                    log.warning(
                        "Could not rebuild %s for the current page range; serving the existing copy",
                        dest,
                    )
        finally:
            os.chdir(_orig)

        if not dest.is_file():
            raise FileNotFoundError(f"Could not create edit PDF at {dest}")
        return dest.resolve()

    def _value_updated(self, column: str) -> None:
        """Run on-change side-effects for *column* without touching widgets.

        Replicates the non-widget parts of ``Reviewer.value_updated()``:

        1. Updates the ``<column>_modified`` timestamp, in UTC.
        2. Sets the ``<column>_created`` timestamp when absent.
        3. Re-evaluates any combinator fields defined in the interface.
        """
        now = dates.utc_timestamp()

        # Modified timestamp
        modified_suffix: str = self._interface["modified_suffix"]
        modified_field = f"{column}_{modified_suffix}"
        try:
            self._data.set_dtype(modified_field, "datetime64[ns]")
            self._data.set_column(modified_field)
            self._data.set_value(now)
        except Exception as exc:
            log.debug("Could not set modified field %r: %s", modified_field, exc)

        # Created timestamp (only when absent)
        created_suffix: str = self._interface["created_suffix"]
        created_field = f"{column}_{created_suffix}"
        try:
            self._data.set_dtype(created_field, "datetime64[ns]")
            current_created = self._data.get_value_column(created_field)
            if pd.isna(current_created) or current_created == "":
                self._data.set_column(created_field)
                self._data.set_value(now)
        except Exception as exc:
            log.debug("Could not set created field %r: %s", created_field, exc)

        # Combinators
        if "combinator" in self._interface:
            for view in self._interface["combinator"]:
                if "field" not in view:
                    continue
                col = view["field"]
                combinator_view = {k: v for k, v in view.items() if k != "field"}
                try:
                    combinator_val = self._data.viewer_to_value(combinator_view)
                    self._data.set_column(col)
                    self._data.set_value(combinator_val)
                except Exception as exc:
                    log.debug("Could not update combinator %r: %s", col, exc)
