"""FastAPI application factory for the referia web display system."""

from __future__ import annotations

import logging
import secrets
import time
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from referia.config.candidates import resolve_candidate_paths
from referia.util import dates
from referia.web.state_worker import StateWorker

log = logging.getLogger(__name__)

_WEB_DIR = Path(__file__).parent
_TEMPLATES_DIR = _WEB_DIR / "templates"
_STATIC_DIR = _WEB_DIR / "static"


def resolve_serve_root(root: str) -> Path:
    """Expand ``~``, resolve, and require *root* to be an existing directory.

    Raises:
        FileNotFoundError: *root* does not exist.
        NotADirectoryError: *root* exists but is not a directory.
    """
    resolved = Path(root).expanduser().resolve()
    if not resolved.exists():
        raise FileNotFoundError(
            f"Serve root does not exist: {root!r} (resolved to {resolved})"
        )
    if not resolved.is_dir():
        raise NotADirectoryError(
            f"Serve root is not a directory: {root!r} (resolved to {resolved})"
        )
    return resolved


def create_app(
    user_file: str = "_referia.yml",
    directory: str = ".",
    root: str | None = None,
    urls: str | None = None,
    compute_profile: str | None = None,
    candidate_paths: list[str] | None = None,
    project_root: str | None = None,
) -> FastAPI:
    """Create and configure a FastAPI application for the given review directory.

    Two modes are supported:

    **Single-config mode** (default)
        ``create_app(user_file="_referia.yml", directory="/path/to/review")``

        Loads exactly one ``_referia.yml`` at startup.  All existing behaviour
        is unchanged.

    **Root-server mode**
        ``create_app(root="/path/to/referia/root")``

        Serves configs under *root*.  Default URL mode is **path** (CIP-000C):
        a directory that holds ``_referia.yml`` / ``_referia.md`` is addressed
        at that relative path.  **Permalink** mode (CIP-0022) builds a tree
        from markdown pages with ``layout: referia`` and ``permalink:``.
        Config loading is deferred to the first request for each path and cached
        thereafter.  ``user_file`` and ``directory`` are ignored when *root* is
        provided.

    Args:
        user_file: Config filename for single-config mode (default: ``_referia.yml``).
        directory: Review directory for single-config mode (default: ``"."``).
        root: Root directory for multi-config mode.  When supplied, ``user_file``
            and ``directory`` are ignored.
        urls: ``path`` or ``permalink``.  ``None`` reads ``referia.urls`` from
            the serve-root ``_config.yml`` (default ``path``).
        project_root: Folder that holds the study's candidate code, when it is
            not the served folder (CIP-002F: serving ``_variants/<name>``).  It
            becomes the confinement root for candidate paths and is added to
            the roots a page may read.  Default: the served folder.
        compute_profile: ``restricted`` (default), ``unrestricted`` or
            ``development``.
        candidate_paths: Candidate code to load (``development`` only).
            Default: ``_compute`` in the project root, when that folder exists.

    Returns:
        Configured FastAPI application instance.
    """
    if candidate_paths and compute_profile != "development":
        raise ValueError(
            "candidate_paths requires compute_profile='development'"
        )
    if compute_profile is not None and compute_profile not in {
        "restricted",
        "unrestricted",
        "development",
    }:
        raise ValueError(
            f"Unknown compute_profile {compute_profile!r}; expected one of "
            "'restricted', 'unrestricted', 'development'."
        )

    app = FastAPI(
        title="Referia Review Interface",
        description="Web-based review interface powered by referia.",
    )

    app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")
    templates = Jinja2Templates(directory=str(_TEMPLATES_DIR))
    app.state.templates = templates
    app.state.start_time = int(time.time())  # cache-buster for static assets
    app.state.page_token = secrets.token_urlsafe(32)
    templates.env.globals["page_token"] = app.state.page_token
    app.state.state_worker = StateWorker()
    app.router.add_event_handler("shutdown", app.state.state_worker.close)
    app.state.compute_profile = compute_profile
    if project_root is not None:
        resolved_project = Path(project_root).expanduser().resolve()
        if not resolved_project.is_dir():
            raise NotADirectoryError(
                f"project root {project_root!r} is not a directory"
            )
        app.state.project_root = str(resolved_project)
    else:
        app.state.project_root = None
    # A pipeline run finds the default under its own root, which can be a
    # subfolder of the served one, so it is passed only the explicit paths.
    app.state.explicit_candidate_paths = (
        [str(p) for p in candidate_paths] if candidate_paths else None
    )
    # Under the development profile, default to the study's _compute folder.
    app.state.candidate_paths = resolve_candidate_paths(
        compute_profile,
        candidate_paths,
        app.state.project_root
        or (Path(root).expanduser() if root is not None else Path(directory)),
    )

    @app.middleware("http")
    async def _capture_inherit_view_query(request, call_next):
        """Per-request view options (CIP-0018). WebReviewer is shared across requests."""
        from referia.config.inherit_view import set_request_query

        token = set_request_query(request.query_params)
        try:
            return await call_next(request)
        finally:
            from referia.config.inherit_view import reset_request_query

            reset_request_query(token)

    # reviewer_cache stores (mtime, WebReviewer) pairs keyed by resolved config path.
    # Used in root-server mode; populated lazily on first request for each path.
    reviewer_cache: dict[str, tuple[float, Any]] = {}
    app.state.reviewer_cache = reviewer_cache

    if root is not None:
        # ── Root-server mode ──────────────────────────────────────────────────
        resolved_root = str(resolve_serve_root(root))
        if app.state.compute_profile == "development" and app.state.candidate_paths:
            from vongole.candidates import load_candidate_paths

            load_candidate_paths(
                app.state.candidate_paths,
                project_root=app.state.project_root or resolved_root,
            )
        from referia.config.permalinks import (
            PermalinkCollisionError,
            URL_MODE_PERMALINK,
            build_permalink_tree,
            resolve_url_mode,
        )

        url_mode = resolve_url_mode(resolved_root, urls)
        app.state.root = resolved_root
        app.state.url_mode = url_mode
        app.state.permalink_tree = None
        if url_mode == URL_MODE_PERMALINK:
            try:
                app.state.permalink_tree = build_permalink_tree(resolved_root)
            except PermalinkCollisionError:
                raise
        app.state.reviewer = None   # no single pre-loaded reviewer
        app.state.user_file = None
        app.state.directory = resolved_root
        # load_errors accumulates {path, type, time} dicts for the /errors page.
        # Exception text stays in the server log (CIP-000E).
        load_errors: list[dict] = []
        app.state.load_errors = load_errors

        # Write WARNING+ messages from all referia/lynguine loggers to a
        # single file at the root so errors are easy to find.
        _log_path = Path(resolved_root) / "referia-server.log"
        try:
            _file_handler = logging.FileHandler(str(_log_path), encoding="utf-8")
            _file_handler.setLevel(logging.WARNING)
            _file_handler.setFormatter(
                logging.Formatter(
                    "%(asctime)s %(levelname)-8s %(name)s: %(message)s"
                )
            )
            for _logger_name in ("referia", "lynguine", ""):
                logging.getLogger(_logger_name).addHandler(_file_handler)
        except OSError as exc:
            log.warning(
                "Could not open server log %s (%s: %s); "
                "continuing without a file log.",
                _log_path,
                type(exc).__name__,
                exc,
            )

        @app.on_event("startup")  # ty: ignore[deprecated]  # lifespan is separate work
        async def _startup_root() -> None:
            log.info(
                "Referia root-server mode active.  "
                "Configs loaded on demand from: %r  "
                "Log: %s",
                resolved_root,
                _log_path,
            )

    else:
        # ── Single-config mode (original behaviour) ───────────────────────────
        resolved_dir = str(Path(directory).resolve())
        if app.state.compute_profile == "development" and app.state.candidate_paths:
            from vongole.candidates import load_candidate_paths

            load_candidate_paths(
                app.state.candidate_paths,
                project_root=app.state.project_root or resolved_dir,
            )
        from referia.config.files import REFERIA_CONFIG_FILENAMES, config_filename

        if (
            not (Path(resolved_dir) / user_file).is_file()
            and user_file in REFERIA_CONFIG_FILENAMES
        ):
            user_file = config_filename(resolved_dir)
        app.state.root = None
        app.state.user_file = user_file
        app.state.directory = resolved_dir
        app.state.reviewer = None   # populated by _startup below

        @app.on_event("startup")  # ty: ignore[deprecated]  # lifespan is separate work
        async def _startup() -> None:
            """Instantiate WebReviewer once at startup so all routes share state."""
            try:
                from referia.assess.web_review import WebReviewer
                app.state.reviewer = WebReviewer(
                    user_file,
                    resolved_dir,
                    compute_profile=app.state.compute_profile,
                    candidate_paths=app.state.candidate_paths,
                    project_root=app.state.project_root or resolved_dir,
                    allowed_roots=(
                        [resolved_dir, app.state.project_root]
                        if app.state.project_root
                        else None
                    ),
                    run_date=dates.utc_today(),
                )
                n = len(app.state.reviewer.index_list())
                log.info(
                    f"WebReviewer initialised: {n} records loaded from "
                    f"{resolved_dir!r}/{user_file!r}"
                )
            except Exception as exc:
                log.warning(
                    "Could not initialise WebReviewer (%s: %s); "
                    "review routes will return 503 until fixed.",
                    type(exc).__name__,
                    exc,
                )
                app.state.reviewer = None

    # Register HTMX routes.
    # /health is registered first, then the single-config router, then the
    # root_router (if in root-server mode).  Order matters because Starlette
    # uses first-match routing and root_router's catch-all
    # ``GET /{config_path:path}`` would otherwise swallow /health.
    @app.get("/health")
    async def health():
        if app.state.root is not None:
            tree = getattr(app.state, "permalink_tree", None)
            return {
                "status": "ok",
                "mode": "root-server",
                "root": app.state.root,
                "url_mode": getattr(app.state, "url_mode", "path"),
                "permalinks": 0 if tree is None else len(tree),
                "configs_cached": len(app.state.reviewer_cache),
            }
        reviewer_ok = app.state.reviewer is not None
        return {
            "status": "ok" if reviewer_ok else "degraded",
            "mode": "single-config",
            "reviewer": "loaded" if reviewer_ok else "failed",
            "config": app.state.user_file,
            "directory": app.state.directory,
        }

    from referia.web.routes import router
    from referia.web import run_routes
    app.include_router(router)
    app.include_router(run_routes.router)

    if root is not None:
        from referia.web.routes import root_router
        from referia.web import pipeline_routes
        app.include_router(pipeline_routes.root_router)  # before the catch-all page route
        app.include_router(root_router)
        app.include_router(run_routes.root_router)

    return app
