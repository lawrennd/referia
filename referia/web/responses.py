"""Error text, escaping and error logging shared by the web routes.

Browser-facing messages come from a fixed catalog; details belong in the server
log (CIP-000E).
"""

from __future__ import annotations

import html
import logging
from typing import Any

log = logging.getLogger(__name__)


def _esc(value: Any) -> str:
    return html.escape(str(value) if value is not None else "")


def _user_error_html(action: str) -> str:
    """Generic browser-facing error; details belong in the server log (CIP-000E)."""
    return (
        f'<span class="status-error">&#10007; {_esc(action)} failed. See server log.</span>'
    )


_BROWSER_ERROR_HINT = "See server log."

# Fixed catalog only (CIP-000E): never interpolate str(exc) or filesystem paths.
_LOAD_FAIL_GENERIC = "Could not load config. See server log and /errors."
_LOAD_FAIL_PATH_ESCAPE = (
    "Could not load config: a configured data path is outside the "
    "allowed serve roots. See server log and /errors."
)


def _load_failure_detail(exc: BaseException) -> str:
    """Browser-facing load-failure text keyed by exception type only.

    Must return fixed catalog strings — never ``str(exc)`` — so PathEscape
    path/root lists stay in the server log (CIP-000E).
    """
    if type(exc).__name__ == "PathEscapeError":
        return _LOAD_FAIL_PATH_ESCAPE
    return _LOAD_FAIL_GENERIC


def _load_failure_hint_for_type(exc_type_name: str) -> str:
    """Same catalog as :func:`_load_failure_detail`, keyed by type name."""
    if exc_type_name == "PathEscapeError":
        return _LOAD_FAIL_PATH_ESCAPE
    return _BROWSER_ERROR_HINT


def _log_route_error(action: str, exc: Exception, **context: Any) -> None:
    extra = " ".join(f"{k}={v!r}" for k, v in context.items())
    log.exception("%s failed %s", action, extra)
