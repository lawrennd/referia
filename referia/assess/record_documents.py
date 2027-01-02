"""Find, prepare and describe the documents a review page shows for one record.

Covers local files, ``editpdf`` copies, ``redactpdf`` copies and ``urls:`` links.

Each function is given the frame, the config directory and the record's index, and keeps
none of them: a reload replaces the reviewer's frame, so a stored one would go stale.
``get_value`` and the frame's own view functions still read the frame's current record,
so *index* must be that record until CIP-0035 makes those reads take an index.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

#: Settings that name a file to show as it is (CIP-0047). ``localfile`` takes any
#: type. The last three are older names for the same thing.
LOCAL_FILE_KINDS = ("localpdf", "localfile", "localdocx", "localvideo", "localipynb")

#: Every setting that web pages show as a document, in the order they are listed.
DOCUMENT_KINDS = (
    "localpdf", "editpdf", "redactpdf",
    "localfile", "localdocx", "localvideo", "localipynb",
)


def _pdf_page_count(path) -> int:
    """Number of pages in the PDF at *path*, via pdftk."""
    import pypdftk

    return int(pypdftk.get_num_pages(str(path)))


def list_url_entries(
    data, views: list, get_value: Callable[[str], Any]
) -> list[dict]:
    """Resolve ``urls:`` entries for the current record.

    Jupyter opens these with ``webbrowser.open``.  The web panel renders
    them as ``<a target="_blank">`` links.

    :return: List of ``{"href": str, "label": str}`` dicts.
    """
    from unidecode import unidecode

    entries: list[dict] = []
    for view in views:
        if not isinstance(view, dict) or "url" not in view:
            continue
        try:
            urlterm = extract_url_term(data, view, get_value)
            href = unidecode(str(view["url"]) + urlterm.replace(" ", "%20"))
        except Exception as exc:
            log.debug("Could not resolve url entry %r: %s", view, exc)
            continue
        if not href:
            continue
        entries.append({"href": href, "label": href})
    return entries


def list_document_entries(
    section: Callable[[str], list],
    find_document: Callable[[str, int], Path | None],
    get_value: Callable[[str], Any],
) -> list[dict]:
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
    :func:`fetch_document`.

    ``in_panel`` is False for a type that the browser cannot show, which is
    offered as a download.  It comes from the file's name: no file is read
    here, because reading one in a cloud folder downloads it.

    ``use_localfile`` is set on a ``localpdf`` entry whose file is not a PDF.

    :param section: Returns the config's entries of one kind.
    :param find_document: Returns the path of entry *n* of a kind, or ``None``.
    :return: List of ``kind``, ``n``, ``label``, ``exists``, ``in_panel`` dicts.
    """
    from referia.util.file_types import file_type, is_pdf_name

    entries: list[dict] = []
    orders: list[float] = []
    for kind in DOCUMENT_KINDS:
        for n, view in enumerate(section(kind)):
            if not isinstance(view, dict):
                continue
            path = find_document(kind, n)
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
                and document_fetch_spec(kind, section(kind), n) is not None
            ):
                entry["fetch"] = True
            if (
                kind == "localpdf"
                and path is not None
                and entry["exists"]
                and not is_pdf_name(path)
            ):
                entry["use_localfile"] = True
            if "visible_if" in view:
                entry["visible_if"] = view["visible_if"]
            if kind == "editpdf":
                page_range = editpdf_page_range(view, get_value)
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


def document_entry_columns(section: Callable[[str], list]) -> set[str]:
    """Columns whose value changes what the document panel shows.

    Covers each document view's ``field``, ``visible_if`` and, for ``editpdf``,
    the ``pages.first`` / ``pages.last`` range fields.
    """
    out: set[str] = set()
    for kind in DOCUMENT_KINDS:
        for view in section(kind):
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


def find_document(
    kind: str,
    n: int,
    views: list,
    *,
    data,
    directory,
    index: Any,
    get_value: Callable[[str], Any],
    copy_file: Callable[..., Any],
) -> Path | None:
    """Return the resolved path for entry *n* of *kind* (see ``DOCUMENT_KINDS``).

    :return: A :class:`~pathlib.Path` or ``None`` if missing or unresolvable.
    """
    if n < 0 or n >= len(views):
        return None
    view = views[n]
    if not isinstance(view, dict):
        return None
    try:
        if kind in LOCAL_FILE_KINDS:
            path = resolve_local_file(data, directory, view, get_value)
        elif kind == "editpdf":
            path = resolve_editpdf_file(
                data, directory, index, view, get_value, copy_file
            )
        elif kind == "redactpdf":
            path = resolve_redactpdf_file(
                data, directory, index, views, view, get_value
            )
        else:
            return None
    except Exception as exc:
        log.debug("Could not resolve %s[%s]: %s", kind, n, exc)
        return None
    return Path(path).expanduser() if path else None


def document_fetch_spec(kind: str, views: list, n: int) -> dict | None:
    """Return the ``fetch:`` compute entry of a ``localpdf`` view, if it has one."""
    if kind != "localpdf":
        return None
    if n < 0 or n >= len(views) or not isinstance(views[n], dict):
        return None
    spec = views[n].get("fetch")
    if not isinstance(spec, dict) or not spec.get("function"):
        return None
    return spec


def fetch_document(
    data, directory, path: Path | None, spec: dict | None
) -> tuple[bool, str]:
    """Put the document at *path* on disk, if it is not there.

    Runs *spec*, the view's ``fetch:`` block. It is a compute entry such as::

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
    if path is None:
        return False, "the record names no file"
    if path.is_file():
        return True, ""
    if spec is None:
        return False, "the file is not on disk"
    compute = data._compute
    _orig = os.getcwd()
    try:
        os.chdir(directory)
        # refresh: without it a filled output column would skip the call.
        plan = compute.plan(data, {**spec, "refresh": True})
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


def allowed_roots(directory, views: list, n: int) -> list:
    """Directories that entry *n* of *views* may legally serve from."""
    roots = [Path(directory).resolve()]
    if n < 0 or n >= len(views) or not isinstance(views[n], dict):
        return roots
    view = views[n]
    for key in ("directory", "sourcedirectory", "storedirectory"):
        raw = view.get(key)
        if not raw:
            continue
        try:
            roots.append(resolve_config_relative_dir(directory, raw))
        except OSError:
            continue
    return roots


def extract_file_value(data, view: dict, get_value: Callable[[str], Any]):
    from referia.util.misc import renderable, tallyable

    if renderable(view):
        return data.view_to_value(view)
    if tallyable(view):
        return data.tally_to_value(view)
    if "field" in view:
        return get_value(view["field"])
    if "file" in view:
        return view["file"]
    return None


def extract_url_term(data, view: dict, get_value: Callable[[str], Any]) -> str:
    from referia.util.misc import renderable, tallyable

    if "field" in view:
        val = get_value(view["field"])
        if isinstance(val, str):
            return val
    if renderable(view):
        return str(data.view_to_value(view) or "")
    if tallyable(view):
        return str(data.tally_to_value(view) or "")
    return ""


def resolve_config_relative_dir(directory, raw: str | None) -> Path:
    """Resolve a YAML directory against the config directory, not process cwd.

    Relative values such as ``../files`` are joined to *directory*.
    Absolute paths and ``$HOME`` / env-expanded paths are left as absolute.
    An empty value means the config directory itself.
    """
    base = Path(directory)
    text = os.path.expandvars(str(raw or "")).strip()
    if not text:
        return base.resolve()
    resolved = Path(text).expanduser()
    if not resolved.is_absolute():
        resolved = base / resolved
    return resolved.resolve()


def resolve_local_file(
    data, directory, view: dict, get_value: Callable[[str], Any]
) -> Path | None:
    val = extract_file_value(data, view, get_value)
    if not isinstance(val, str) or not val:
        return None
    return resolve_config_relative_dir(directory, view.get("directory")) / Path(val)


def editpdf_page_range(
    view: dict, get_value: Callable[[str], Any]
) -> tuple[int, int] | None:
    """Return ``(first, last)`` from the view's ``pages`` fields, or None when unset."""
    from referia.util.misc import notempty

    pages = view.get("pages")
    if not isinstance(pages, dict) or "first" not in pages or "last" not in pages:
        return None
    try:
        first = get_value(pages["first"])
        last = get_value(pages["last"])
        if not (notempty(first) and notempty(last)):
            return None
        return int(first), int(last)
    except (KeyError, TypeError, ValueError):
        return None


def edit_pdf_is_stale(dest, view: dict, get_value: Callable[[str], Any]) -> bool:
    """True when *dest* does not hold the page count the view's range asks for."""
    page_range = editpdf_page_range(view, get_value)
    if page_range is None:
        return False
    first, last = page_range
    try:
        count = _pdf_page_count(dest)
    except Exception as exc:
        log.debug("Could not count pages in %s: %s", dest, exc)
        return False
    return count != abs(last - first) + 1


def resolve_editpdf_file(
    data,
    directory,
    index: Any,
    view: dict,
    get_value: Callable[[str], Any],
    copy_file: Callable[..., Any],
) -> Path | None:
    """Serve the page-range extract (rebuilt when stale), else the annotated copy, else the source."""
    from referia.util.files import to_valid_file
    from referia.util.misc import renderable

    val = extract_file_value(data, view, get_value)
    if not isinstance(val, str) or not val:
        return None
    source_dir = resolve_config_relative_dir(directory, view.get("sourcedirectory"))
    store_raw = view.get("storedirectory")
    store_dir = (
        resolve_config_relative_dir(directory, store_raw) if store_raw else None
    )
    orig = source_dir / Path(val)
    if "name" in view:
        stub = str(view["name"]) + ".pdf"
    elif renderable(view):
        stub = data.view_to_tmpname(view) + ".pdf"
    else:
        stub = orig.name
    dest_name = to_valid_file(str(index)) + "_" + to_valid_file(stub)
    dest = (store_dir / dest_name) if store_dir is not None else None
    if dest is not None and dest.is_file() and not edit_pdf_is_stale(dest, view, get_value):
        return dest
    if dest is not None and editpdf_page_range(view, get_value) is not None and orig.is_file():
        # A page-range view must not fall back to the whole source PDF.
        try:
            return prepare_edit_pdf(data, directory, index, view, get_value, copy_file)
        except Exception as exc:
            log.warning(f"Could not extract pages for editpdf {view.get('name')!r}: {exc}")
    return orig


def redactpdf_dest(
    data, directory, index: Any, view: dict, get_value: Callable[[str], Any]
) -> tuple[Path, Path] | None:
    """Destination path for a ``redactpdf`` entry (may not exist yet)."""
    from referia.util.files import to_valid_file
    from referia.util.misc import renderable

    val = extract_file_value(data, view, get_value)
    if not isinstance(val, str) or not val:
        return None
    if "storedirectory" not in view or "sourcedirectory" not in view:
        raise ValueError(
            "redactpdf entry requires sourcedirectory and storedirectory"
        )
    source_dir = resolve_config_relative_dir(directory, view.get("sourcedirectory"))
    store_dir = resolve_config_relative_dir(directory, view.get("storedirectory"))
    orig = source_dir / Path(val)
    if "name" in view:
        stub = str(view["name"]) + ".pdf"
    elif renderable(view):
        stub = data.view_to_tmpname(view) + ".pdf"
    else:
        stub = f"redacted_{orig.name}"
    dest_name = to_valid_file(str(index)) + "_" + to_valid_file(stub)
    return store_dir / dest_name, orig


def redactpdf_auto_prepare(view: dict) -> bool:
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


def resolve_redactpdf_file(
    data,
    directory,
    index: Any,
    views: list,
    view: dict,
    get_value: Callable[[str], Any],
) -> Path | None:
    """Return the redacted view copy when prepared; otherwise ``None``.

    Unlike ``editpdf``, we never fall back to the source — serving the
    unredacted paper under a redactpdf slot would defeat the purpose.

    When ``auto`` / ``prepare: auto`` is set and terms are present, missing
    store copies are built via :func:`ensure_redact_pdf` on resolve.
    """
    dest_orig = redactpdf_dest(data, directory, index, view, get_value)
    if dest_orig is None:
        return None
    dest, _orig = dest_orig
    if dest.is_file():
        return dest
    if not redactpdf_auto_prepare(view):
        return None
    if not redact_terms_from_view(data, view, get_value):
        return None
    n = None
    for i, candidate in enumerate(views):
        if not isinstance(candidate, dict):
            continue
        try:
            found = redactpdf_dest(data, directory, index, candidate, get_value)
            if found == dest_orig:
                n = i
                break
        except Exception:
            continue
    if n is None:
        return None
    try:
        prepared, _result = ensure_redact_pdf(
            data, directory, index, views, n, get_value
        )
        return prepared
    except Exception as exc:
        log.debug("auto redactpdf prepare failed for index %s: %s", n, exc)
        return None


def redact_terms_from_view(data, view: dict, get_value: Callable[[str], Any]) -> list:
    """Build RedactTerms from ``terms_field``, ``terms``, or liquid."""
    from referia.util.misc import renderable

    raw_terms: list = []
    if "terms_field" in view:
        cell = get_value(view["terms_field"])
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
        rendered = data.view_to_value(view)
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


def ensure_redact_pdf(
    data,
    directory,
    index: Any,
    views: list,
    n: int,
    get_value: Callable[[str], Any],
) -> tuple[Path, dict]:
    """Apply ``redactpdf[n]`` into ``storedirectory`` via lynguine ``redact_pdf``.

    Source under ``sourcedirectory`` is never modified. Returns
    ``(dest_path, result_dict)`` where ``result_dict`` carries match counts
    and warnings from lynguine.
    """
    if n < 0 or n >= len(views) or not isinstance(views[n], dict):
        raise IndexError(f"No redactpdf entry at index {n}")
    view = views[n]
    dest_orig = redactpdf_dest(data, directory, index, view, get_value)
    if dest_orig is None:
        raise FileNotFoundError(f"No file value for redactpdf[{n}]")
    dest, orig = dest_orig
    if not orig.is_file():
        raise FileNotFoundError(f"Source PDF not found: {orig}")

    terms = redact_terms_from_view(data, view, get_value)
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
        os.chdir(directory)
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


def prepare_edit_pdf(
    data,
    directory,
    index: Any,
    view: dict,
    get_value: Callable[[str], Any],
    copy_file: Callable[..., Any],
) -> Path:
    """Copy/extract one ``editpdf`` *view* into its ``storedirectory``."""
    from referia.util.files import to_valid_file
    from referia.util.misc import renderable

    val = extract_file_value(data, view, get_value)
    if not isinstance(val, str) or not val:
        raise FileNotFoundError(f"No file value for editpdf {view.get('name')!r}")
    if "storedirectory" not in view or "sourcedirectory" not in view:
        raise ValueError("editpdf entry requires sourcedirectory and storedirectory")

    source_dir = resolve_config_relative_dir(directory, view.get("sourcedirectory"))
    store_dir = resolve_config_relative_dir(directory, view.get("storedirectory"))
    orig = source_dir / Path(val)
    if "name" in view:
        stub = str(view["name"]) + ".pdf"
    elif renderable(view):
        stub = data.view_to_tmpname(view) + ".pdf"
    else:
        stub = orig.name
    dest_name = to_valid_file(str(index)) + "_" + to_valid_file(stub)
    dest = store_dir / dest_name

    _orig = os.getcwd()
    try:
        os.chdir(directory)
        store_dir.mkdir(parents=True, exist_ok=True)
        if not dest.is_file() or edit_pdf_is_stale(dest, view, get_value):
            # Build beside dest so a failed rebuild keeps the existing copy.
            staging = dest.with_name(dest.stem + ".partial.pdf")
            staging.unlink(missing_ok=True)
            copy_file(str(orig), str(staging), view, data)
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
