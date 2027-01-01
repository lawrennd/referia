"""Find the configs under a served root and list them on a page.

Covers config metadata, grouping and filtering, and the directory listing's HTML.
Nothing here loads a ``WebReviewer``.
"""

from __future__ import annotations

import html
import logging
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import HTMLResponse

from referia.config.files import iter_configs
from referia.web.path_safety import PathOutsideRootError, safe_path_under_root
from referia.web.responses import _esc

log = logging.getLogger(__name__)

_PARSE_FAIL_TOOLTIP = "Failed to parse. See server log."


def _read_config_meta(yml_path: Path) -> dict:
    """Return display metadata from a ``_referia.yml`` without loading WebReviewer.

    Extracts ``title``, ``description``, ``date``, ``current``, and
    ``inherit_abs`` via ``yaml.safe_load``.  Any parse error logs the exception
    and returns ``{"_error": True}`` so a bad yml never breaks the listing page
    and exception text never reaches the browser (CIP-000E).

    ``date`` is normalised to an ISO-format string (``"YYYY-MM-DD"``).
    ``current`` is coerced to a plain Python ``bool``.
    ``inherit_abs`` is the resolved absolute ``Path`` of the inherited config
    directory, or ``None`` if no ``inherit`` section is present.
    """
    try:
        from referia.config.files import read_config_mapping

        data = read_config_mapping(yml_path)
        if not isinstance(data, dict):
            return {}
        raw_date = data.get("date")
        date_str: str | None = None
        if raw_date is not None:
            try:
                import datetime
                if isinstance(raw_date, (datetime.date, datetime.datetime)):
                    date_str = raw_date.strftime("%Y-%m-%d")
                else:
                    # Validate it looks like a date string.
                    datetime.date.fromisoformat(str(raw_date))
                    date_str = str(raw_date)
            except (ValueError, TypeError):
                pass

        inherit_abs: Path | None = None
        raw_inherit = data.get("inherit")
        if isinstance(raw_inherit, dict):
            rel_dir = raw_inherit.get("directory")
            if rel_dir:
                try:
                    inherit_abs = (yml_path.parent / str(rel_dir)).resolve()
                except Exception:
                    pass

        return {
            "title": data.get("title") or data.get("name"),
            "description": data.get("description"),
            "date": date_str,
            "current": bool(data.get("current", False)),
            "inherit_abs": inherit_abs,
        }
    except Exception as exc:
        log.warning("Failed to parse config %s: %s", yml_path, exc)
        return {"_error": True}


def _list_sub_configs(root: str, url_path: str) -> list[dict]:
    """Return all ``_referia.yml`` configs under *url_path* grouped for display.

    Each entry contains:

    * ``url``         — root-relative URL with trailing slash (links to the review)
    * ``label``       — display label (path relative to the immediate group dir)
    * ``title``       — human-readable title from ``_referia.yml``, or leaf name
    * ``description`` — short description, or ``None``
    * ``date``        — ISO date string from ``_referia.yml``, or ``None``
    * ``current``     — bool from ``_referia.yml`` ``current`` field
    * ``group``       — name of the immediate child of *search_base* (section key)
    * ``group_url``   — root-relative URL with trailing slash for the group dir
    """
    root_path = Path(root).resolve()
    clean = url_path.strip("/")
    try:
        search_base = safe_path_under_root(root_path, clean) if clean else root_path
    except PathOutsideRootError:
        return []
    if not search_base.is_dir():
        return []

    configs: list[dict[str, Any]] = []
    for yml in iter_configs(search_base):
        try:
            rel_from_root = yml.parent.relative_to(root_path)
            rel_from_base = yml.parent.relative_to(search_base)
        except ValueError:
            continue

        parts = rel_from_base.parts
        if parts:
            group_name = parts[0]
            group_abs = search_base / parts[0]
            label = str(Path(*parts[1:])) if len(parts) > 1 else parts[0]
        else:
            group_name = ""
            group_abs = search_base
            label = yml.parent.name

        try:
            group_rel_from_root = group_abs.relative_to(root_path)
            group_url = "/" + str(group_rel_from_root) + "/"
        except ValueError:
            group_url = "/"

        meta = _read_config_meta(yml)
        configs.append({
            "url": "/" + str(rel_from_root) + "/",
            "label": label,
            "title": meta.get("title") or yml.parent.name,
            "description": meta.get("description"),
            "date": meta.get("date"),
            "current": meta.get("current", False),
            "group": group_name,
            "group_url": group_url,
            "_inherit_abs": meta.get("inherit_abs"),  # resolved Path or None
            "error": bool(meta.get("_error")),
            "yml_path": str(yml),
        })

    # Resolve inherit_abs → root-relative URL and inherit_title.
    url_to_config = {c["url"]: c for c in configs}
    for c in configs:
        inherit_abs = c.pop("_inherit_abs", None)
        inherit_url: str | None = None
        inherit_title: str | None = None
        if inherit_abs is not None:
            try:
                inherit_rel = inherit_abs.relative_to(root_path)
                inherit_url = "/" + str(inherit_rel) + "/"
                parent_cfg = url_to_config.get(inherit_url)
                if parent_cfg:
                    inherit_title = parent_cfg.get("title")
            except ValueError:
                # Parent is outside the root tree — keep inherit_url as None
                # but record that it exists (so we can show a plain label).
                try:
                    inherit_title = inherit_abs.name
                except Exception:
                    pass
        c["inherit_url"] = inherit_url
        c["inherit_title"] = inherit_title

    return configs


def _list_permalink_configs(tree) -> list[dict]:
    """Directory-listing rows from a CIP-0022 permalink tree (hub omitted)."""
    configs = []
    for permalink, entry in sorted(tree.items(), key=lambda kv: kv[0]):
        if permalink == "/":
            continue
        path = entry.path
        meta = _read_config_meta(path)
        stem = path.stem
        configs.append({
            "url": permalink,
            "label": stem,
            "title": meta.get("title") or stem,
            "description": meta.get("description"),
            "date": meta.get("date"),
            "current": meta.get("current", False),
            "group": "",
            "group_url": "/",
            "inherit_url": None,
            "inherit_title": None,
            "error": bool(meta.get("_error")),
            "yml_path": str(path),
        })
    return configs


def _configs_under(request: Request, url_path: str = "") -> list[dict]:
    tree = getattr(request.app.state, "permalink_tree", None)
    if tree is not None:
        return _list_permalink_configs(tree)
    return _list_sub_configs(request.app.state.root, url_path)


def _topo_sort_group(entries: list[dict]) -> list[dict]:
    """Return *entries* with parents before their children (topological order).

    Entries that form no parent-child relationship keep their original order.
    Cycles (unlikely but possible with hand-edited YAMLs) are broken by
    skipping already-visited nodes.
    """
    url_set = {e["url"] for e in entries}
    url_to_entry = {e["url"]: e for e in entries}
    result: list[dict] = []
    visited: set[str] = set()

    def visit(url: str) -> None:
        if url in visited:
            return
        visited.add(url)
        e = url_to_entry.get(url)
        if e is None:
            return
        parent_url = e.get("inherit_url")
        if parent_url and parent_url in url_set:
            visit(parent_url)
        result.append(e)

    for e in entries:
        visit(e["url"])

    return result


def _inherit_depth(url: str, url_set: set, url_to_inherit: dict, _seen: set | None = None) -> int:
    """Return how many ancestors within *url_set* this entry has (chain depth)."""
    if _seen is None:
        _seen = set()
    if url in _seen:
        return 0  # cycle guard
    _seen.add(url)
    parent = url_to_inherit.get(url)
    if parent and parent in url_set:
        return 1 + _inherit_depth(parent, url_set, url_to_inherit, _seen)
    return 0


def _current_only_from_param(current: str | None) -> bool:
    """Resolve the Current-only listing filter from the ``current`` query param.

    Defaults to on when the param is absent so root listings focus on
    work-in-progress.  Pass ``current=0`` to show all configs.
    """
    return current != "0"


def _filter_configs(
    configs: list[dict],
    *,
    after: str | None = None,
    before: str | None = None,
    current_only: bool = False,
) -> list[dict]:
    """Return only those configs matching the supplied filter criteria.

    * ``after``        — include configs whose ``date`` >= this ISO string
    * ``before``       — include configs whose ``date`` <= this ISO string
    * ``current_only`` — if ``True``, include only configs where ``current`` is truthy

    Configs with no ``date`` field pass through date filters unchanged (we
    cannot exclude what we cannot measure).
    """
    import datetime

    result = []
    for c in configs:
        if current_only and not c.get("current"):
            continue
        cfg_date_str = c.get("date")
        if cfg_date_str:
            try:
                cfg_date = datetime.date.fromisoformat(cfg_date_str)
                if after:
                    if cfg_date < datetime.date.fromisoformat(after):
                        continue
                if before:
                    if cfg_date > datetime.date.fromisoformat(before):
                        continue
            except ValueError:
                pass  # malformed date — let it through
        result.append(c)
    return result


def _pipeline_link(request: Request, url_path: str) -> str | None:
    """Address of the pipeline page of the study at *url_path*, if it is one (CIP-0045)."""
    from referia.web.pipeline_routes import has_pipeline, pipeline_url

    try:
        folder = safe_path_under_root(request.app.state.root, url_path)
    except PathOutsideRootError:
        return None
    return pipeline_url(url_path) if has_pipeline(folder) else None


def _render_directory_listing(
    url_path: str,
    configs: list[dict],
    *,
    after: str | None = None,
    before: str | None = None,
    current_only: bool = False,
    pipeline_link: str | None = None,
) -> HTMLResponse:
    """Return an HTML directory-listing page with sections grouped by subdirectory.

    Includes a ``..`` navigation link (except at the root), a filter form for
    date range and current-only filtering, and renders title, date, and
    description for each config.
    """
    breadcrumb = url_path.strip("/")
    page_title = breadcrumb or "Referia"

    # ── Parent (up-one) link ────────────────────────────────────────────────
    if breadcrumb:
        parts = breadcrumb.split("/")
        parent = "/" + "/".join(parts[:-1]) + "/" if len(parts) > 1 else "/"
        up_link = f'<p class="up"><a href="{html.escape(parent, quote=True)}">&uarr; ..</a></p>'
    else:
        up_link = ""

    # ── Error banner (shown only when there are parse failures) ─────────────
    error_count = sum(1 for c in configs if c.get("error"))
    if error_count:
        error_banner = (
            f'<p class="error-banner">'
            f'&#x26A0;&#xFE0F;&nbsp;{error_count} config(s) failed to parse. '
            f'<a href="/errors">View errors &rarr;</a>'
            f'</p>'
        )
    else:
        error_banner = ""

    # ── Filter form ─────────────────────────────────────────────────────────
    after_val = _esc(after or "")
    before_val = _esc(before or "")
    current_checked = ' checked' if current_only else ''
    # Checkbox before hidden so a checked submit sends current=1 first
    # (FastAPI takes the first value).  Unchecked sends only current=0.
    # Clear resets dates but leaves Current on (default when param absent).
    filter_form = f"""<form class="filters" method="get">
  <label>After&nbsp;<input type="date" name="after" value="{after_val}"></label>
  <label>Before&nbsp;<input type="date" name="before" value="{before_val}"></label>
  <label><input type="checkbox" name="current" value="1"{current_checked}> Current only</label>
  <input type="hidden" name="current" value="0">
  <button type="submit">Filter</button>
  <a class="clear" href="?">Clear</a>
</form>"""

    # ── Group and render entries ─────────────────────────────────────────────
    groups: dict[str, dict] = {}
    for c in configs:
        g = c["group"]
        if g not in groups:
            groups[g] = {"name": g, "url": c["group_url"], "entries": []}
        groups[g]["entries"].append(c)

    # All URLs in the full config list (for cross-group parent detection).
    all_urls = {c["url"] for c in configs}

    sections: list[str] = []
    for gdata in groups.values():
        entries = gdata["entries"]
        url_set = {e["url"] for e in entries}
        url_to_inherit = {e["url"]: e.get("inherit_url") for e in entries}

        sorted_entries = _topo_sort_group(entries)

        items: list[str] = []
        for e in sorted_entries:
            depth = _inherit_depth(e["url"], url_set, url_to_inherit)
            indent_style = f"margin-left:{depth * 1.4}rem;" if depth else ""
            indent_marker = "&#x21b3;&nbsp;" if depth else ""  # ↳

            date_span = (
                f'<span class="date">{_esc(e["date"])}</span>'
                if e.get("date") else ""
            )
            current_badge = (
                '<span class="badge-current">current</span>'
                if e.get("current") else ""
            )
            desc_span = (
                f'<span class="desc">{_esc(e["description"])}</span>'
                if e.get("description") else ""
            )

            # Cross-group inheritance annotation: parent is known but outside
            # this group (either in another group or entirely outside root).
            cross_inherit_html = ""
            inh_url = e.get("inherit_url")
            inh_title = e.get("inherit_title")
            if inh_url and inh_url not in url_set:
                # Parent is in a different group within root — link to it.
                label_text = _esc(inh_title or inh_url)
                if inh_url in all_urls:
                    cross_inherit_html = (
                        f'<span class="inherits-from">'
                        f'inherits&nbsp;<a href="{html.escape(inh_url, quote=True)}">{label_text}</a>'
                        f'</span>'
                    )
                else:
                    cross_inherit_html = (
                        f'<span class="inherits-from">'
                        f'inherits&nbsp;{label_text}'
                        f'</span>'
                    )
            elif inh_url is None and e.get("inherit_title"):
                # Parent resolved but is outside root tree.
                cross_inherit_html = (
                    f'<span class="inherits-from">'
                    f'inherits&nbsp;{_esc(e["inherit_title"])}'
                    f'</span>'
                )

            error_indicator = ""
            if e.get("error"):
                error_title = html.escape(_PARSE_FAIL_TOOLTIP, quote=True)
                error_indicator = (
                    f' <a href="/errors" class="error-icon" title="{error_title}">'
                    f'&#x26A0;&#xFE0F;</a>'
                )

            items.append(
                f'<li style="{indent_style}">'
                f'{indent_marker}'
                f'<a href="{html.escape(e["url"], quote=True)}">{_esc(e["title"])}</a>'
                f'{error_indicator}{current_badge}{date_span}'
                f'{cross_inherit_html}'
                f'{desc_span}'
                f'</li>'
            )
        items_html = "\n".join(items)
        if gdata["name"]:
            heading = (
                f'<h2><a href="{html.escape(gdata["url"], quote=True)}">'
                f'{_esc(gdata["name"])}/</a></h2>'
            )
        else:
            heading = ""
        sections.append(f"<section>{heading}<ul>{items_html}</ul></section>")

    body = "\n".join(sections) if sections else "<p>No reviews found.</p>"
    if pipeline_link:
        body += (
            f'\n<p class="pipeline-link"><a href="{html.escape(pipeline_link, quote=True)}">'
            "Pipeline &rarr;</a></p>"
        )
    # Escape at the HTML sink so CodeQL sees html.escape (CIP-000E alert #12).
    label = f"/{html.escape(breadcrumb)}" if breadcrumb else "root"
    page_html = f"""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>{_esc(page_title)}</title>
<style>
  body{{font-family:system-ui,sans-serif;max-width:760px;margin:3rem auto;padding:0 1.5rem;}}
  h1{{font-size:1.4rem;margin-bottom:.5rem;}}
  .up{{margin:0 0 1rem;font-size:.9rem;}}
  .up a{{color:#555;text-decoration:none;}}
  .up a:hover{{text-decoration:underline;}}
  .filters{{display:flex;flex-wrap:wrap;gap:.6rem;align-items:center;
            background:#f5f5f5;border:1px solid #ddd;border-radius:6px;
            padding:.6rem .8rem;margin-bottom:1.5rem;font-size:.875rem;}}
  .filters label{{display:flex;align-items:center;gap:.3rem;}}
  .filters input[type=date]{{font-size:.85rem;padding:.15rem .3rem;}}
  .filters button{{padding:.2rem .7rem;cursor:pointer;}}
  .filters a.clear{{color:#666;font-size:.85rem;text-decoration:none;}}
  .filters a.clear:hover{{text-decoration:underline;}}
  h2{{font-size:1.05rem;color:#555;margin:1.5rem 0 .4rem;
      border-bottom:1px solid #e0e0e0;padding-bottom:.3rem;}}
  h2 a{{color:#2e6da4;text-decoration:none;}}
  h2 a:hover{{text-decoration:underline;}}
  ul{{list-style:none;padding:0 0 0 1rem;margin:.2rem 0;}}
  li{{padding:.3rem 0;line-height:1.4;}}
  li a{{color:#1a4f7a;font-weight:500;text-decoration:none;}}
  li a:hover{{text-decoration:underline;}}
  .date{{margin-left:.6rem;font-size:.8rem;color:#777;font-variant-numeric:tabular-nums;}}
  .badge-current{{margin-left:.5rem;font-size:.7rem;font-weight:600;
                  background:#d4edda;color:#155724;border-radius:3px;
                  padding:.1rem .35rem;vertical-align:middle;}}
  .desc{{display:block;font-size:.85rem;color:#666;margin-top:.1rem;}}
  .inherits-from{{margin-left:.6rem;font-size:.78rem;color:#888;font-style:italic;}}
  .inherits-from a{{color:#888;text-decoration:none;}}
  .inherits-from a:hover{{text-decoration:underline;}}
  .error-banner{{background:#fff3cd;border:1px solid #ffc107;border-radius:6px;
                 padding:.5rem .9rem;font-size:.9rem;margin-bottom:1rem;}}
  .error-banner a{{color:#856404;font-weight:500;}}
  .error-icon{{text-decoration:none;margin-left:.3rem;}}
  section{{margin-bottom:.5rem;}}
</style>
</head>
<body>
<h1>Reviews under <code>{label}</code></h1>
{up_link}
{error_banner}
{filter_form}
{body}
</body>
</html>"""
    return HTMLResponse(page_html)
