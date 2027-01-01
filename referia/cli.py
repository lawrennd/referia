"""Command-line entry point for referia.

Usage::

    # Single-config mode (original):
    uv run referia serve [--config _referia.yml] [--directory .] \\
                             [--host 127.0.0.1] [--port 8000]

    # Root-server mode (multi-config):
    uv run referia serve --root ~/OneDrive/referia/ [--host 127.0.0.1] [--port 8000]
"""

import argparse
import ipaddress
import logging
import shutil
import signal
import socket
import sys
import time

log = logging.getLogger(__name__)


def _run_date(text: str):
    """The value of ``--run-date``."""
    from referia.util.dates import parse_iso_date

    try:
        return parse_iso_date(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="referia",
        description="Referia review tools",
    )
    subparsers = parser.add_subparsers(dest="command")

    serve = subparsers.add_parser(
        "serve",
        help="Start the web review interface",
        description=(
            "Serve a referia review session as a local web application.  "
            "Open the printed URL in any browser.\n\n"
            "Single-config mode: serve one _referia.yml from a specific directory.\n"
            "Root-server mode (--root): serve any _referia.yml found under a root "
            "directory, each addressable by its path in the URL."
        ),
    )
    serve.add_argument(
        "--config",
        default="_referia.yml",
        metavar="FILE",
        help="Config filename for single-config mode (default: _referia.yml). "
             "Ignored when --root is supplied.",
    )
    serve.add_argument(
        "--directory",
        default=None,
        metavar="DIR",
        help="Review directory for single-config mode (default: current directory). "
             "Cannot be combined with --root.",
    )
    serve.add_argument(
        "--root",
        default=None,
        metavar="DIR",
        help="Root directory for multi-config (root-server) mode.  When given, "
             "all _referia.yml files found under this directory are served at "
             "their relative path (e.g. /theses/examined/introduction/).  "
             "Cannot be combined with --directory.",
    )
    serve.add_argument(
        "--urls",
        choices=["path", "permalink"],
        default=None,
        help=(
            "Root-server URL mode (CIP-0022).  'path' maps a directory "
            "that holds _referia.yml; 'permalink' maps layout: referia "
            "markdown via frontmatter permalink.  Default: referia.urls "
            "in the serve-root _config.yml, or path."
        ),
    )
    serve.add_argument(
        "--project-root",
        dest="project_root",
        default=None,
        metavar="DIR",
        help=(
            "Folder that holds the study's candidate code when it is not the "
            "served folder (CIP-002F).  Use it to serve a variant: "
            "--root _variants/k60 --project-root .  Candidate paths must "
            "still resolve inside this folder."
        ),
    )
    serve.add_argument(
        "--host",
        default="127.0.0.1",
        help=(
            "Network interface to bind (default: 127.0.0.1).  An address that "
            "other machines can reach also needs --insecure-no-auth."
        ),
    )
    serve.add_argument(
        "--insecure-no-auth",
        dest="insecure_no_auth",
        action="store_true",
        help=(
            "Allow --host to be reachable from other machines although referia "
            "has no authentication (CIP-0038).  Anyone who can connect can read "
            "and change the reviews."
        ),
    )
    serve.add_argument(
        "--port",
        type=int,
        default=8000,
        help="TCP port to listen on (default: 8000)",
    )
    serve.add_argument(
        "--compute-profile",
        dest="compute_profile",
        choices=["restricted", "unrestricted", "development"],
        default=None,
        help=(
            "Compute profile override (CIP-002A / vongole CIP-000A).  "
            "Default: restricted.  Use 'development' to iterate on staged "
            "@candidate functions, loaded from _compute/ in the project root "
            "unless --candidate-path is given."
        ),
    )
    serve.add_argument(
        "--candidate-path",
        dest="candidate_paths",
        action="append",
        default=None,
        metavar="PATH",
        help=(
            "Directory or .py file inside the serve root containing "
            "@vongole.candidates.candidate functions (repeatable; requires "
            "--compute-profile development).  Replaces the default, _compute/ "
            "in the project root when that folder exists."
        ),
    )

    check = subparsers.add_parser(
        "check",
        help="Lint all _referia.yml files under a root directory",
        description=(
            "Scan every _referia.yml under --root and report any YAML parse "
            "errors.  Exits 0 when all configs are valid, non-zero otherwise.  "
            "Use --format json to get machine-readable output suitable for "
            "piping to an LLM for automated fixing."
        ),
    )
    check.add_argument(
        "--root",
        required=True,
        metavar="DIR",
        help="Root directory to scan recursively for _referia.yml files.",
    )
    check.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format: 'text' (default, human-readable) or 'json' (LLM-friendly).",
    )
    check.add_argument(
        "--errors-only",
        action="store_true",
        help="In text mode, suppress the summary and show only failing files.",
    )

    migrate = subparsers.add_parser(
        "migrate",
        help="Stamp or rewrite _referia.yml dialect versions",
        description=(
            "Migrate referia config dialects under --root.  "
            "Default is dry-run full rewrite.  Use --stamp-only to insert "
            "referia_config_version without rewriting keys; "
            "add --write to apply changes.  Full rewrite may lose comments."
        ),
    )
    migrate.add_argument(
        "--root",
        required=True,
        metavar="DIR",
        help="Root directory to scan recursively for _referia.yml files.",
    )
    migrate.add_argument(
        "--stamp-only",
        action="store_true",
        help="Insert referia_config_version only (no key rewrites).",
    )
    migrate.add_argument(
        "--write",
        action="store_true",
        help="Apply changes. Without this flag, only report what would happen.",
    )
    migrate.add_argument(
        "--in-place",
        action="store_true",
        help=(
            "With full rewrite --write: overwrite originals (keeps .bak). "
            "Default write target is sibling _referia.migrated.yml. "
            "Ignored with --stamp-only."
        ),
    )
    migrate.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format: 'text' (default) or 'json'.",
    )

    run = subparsers.add_parser(
        "run",
        help="Run a chained pipeline's execute buttons stage by stage",
        description=(
            "Open each layout: referia stage under --root in pipeline order, "
            "run the PopulateButtons listed in its execute key over every "
            "row, save, and move on (CIP-002D).  Stages before the run range "
            "are not run; their saved outputs must already exist.  After "
            "changing parameters, pass --refresh: filled rows are otherwise "
            "kept.  Each run's record (_runs/<run_id>/run.yml) names who "
            "launched it: REFERIA_ACTOR if set, else your user name."
        ),
    )
    run.add_argument(
        "--root",
        default=".",
        metavar="DIR",
        help="Study root holding the stage markdown files (default: .).",
    )
    run.add_argument(
        "--to",
        default=None,
        metavar="STAGE",
        help="Last stage to run; its ancestors are in scope (default: every stage).",
    )
    run.add_argument(
        "--from",
        dest="from_stage",
        default=None,
        metavar="STAGE",
        help="First stage to run; earlier stages must already have saved output.",
    )
    run.add_argument(
        "--only",
        default=None,
        metavar="STAGE",
        help="Run a single stage (same as --from STAGE --to STAGE).",
    )
    run.add_argument(
        "--run-date",
        dest="run_date",
        type=_run_date,
        default=None,
        metavar="YYYY-MM-DD",
        help=(
            "Date to give the flows as run_date, for example to repeat an "
            "earlier run (default: today's date in UTC) (CIP-0046)."
        ),
    )
    run.add_argument(
        "--dry-run",
        action="store_true",
        help="Report stages, buttons and row counts without running anything.",
    )
    run.add_argument(
        "--refresh",
        action="store_true",
        help="Rerun filled rows instead of skipping them.",
    )
    run.add_argument(
        "--allow-partial",
        action="store_true",
        help="Continue past stages with failed rows and list the failures.",
    )
    run.add_argument(
        "--accept",
        action="append",
        default=None,
        metavar='"NAME: REASON"',
        help=(
            "Accept a failed check with a reason (repeatable). A run is "
            "accepted when every check passes or has a reason; accepted runs "
            "are what max_change compares with."
        ),
    )
    run.add_argument(
        "--yes",
        action="store_true",
        help="Do not ask for confirmation before external (e.g. LLM) calls.",
    )
    run.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format for --dry-run and the run summary.",
    )
    run.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help=(
            "Print a progress line after each populate batch (rows done, "
            "failures, rate, time left) and the cause of any failed rows."
        ),
    )
    run.add_argument(
        "--entry-point",
        dest="entry_point",
        default="cli",
        help=argparse.SUPPRESS,
    )
    run.add_argument("--run-id", dest="run_id", default=None, help=argparse.SUPPRESS)
    # Set by RunButton, whose process would otherwise report the server's account.
    run.add_argument("--launched-by", dest="launched_by", default=None, help=argparse.SUPPRESS)
    run.add_argument(
        "--compute-profile",
        dest="compute_profile",
        choices=["restricted", "unrestricted", "development"],
        default=None,
        help="Compute profile override, as for serve.",
    )
    run.add_argument(
        "--candidate-path",
        dest="candidate_paths",
        action="append",
        default=None,
        metavar="PATH",
        help=(
            "Candidate function path (repeatable; requires --compute-profile "
            "development).  Replaces the default, _compute/ in the study root "
            "when that folder exists."
        ),
    )
    run.add_argument(
        "--no-snapshot",
        dest="snapshot",
        action="store_false",
        help="Do not copy the run stages' existing stores to _snapshots/ first.",
    )
    which = run.add_mutually_exclusive_group()
    which.add_argument(
        "--variant",
        default=None,
        metavar="NAME",
        help=(
            "Build or refresh _variants/NAME/ (also on --dry-run) and run it; "
            "--from defaults to the variant's first changed stage (CIP-002F)."
        ),
    )
    which.add_argument(
        "--all-variants",
        dest="all_variants",
        action="store_true",
        help=(
            "Run every declared variant in turn, stopping at the first failure "
            "unless --allow-partial."
        ),
    )
    run.add_argument(
        "--variants-file",
        dest="variants_file",
        default="_data/10_multiverse/variants.yml",
        metavar="PATH",
        help="Variant declarations, relative to --root (default: %(default)s).",
    )

    stop = subparsers.add_parser(
        "stop",
        help="Ask the active referia run to stop",
        description=(
            "Ask the run holding the study-root lock to stop after its current "
            "batch (the rows done so far are saved), or with --now to stop at "
            "once (the current batch is lost) (CIP-0031).  Does not wait for "
            "the run to end."
        ),
    )
    stop.add_argument("--root", default=".", metavar="DIR",
                      help="Study root of the run (default: .).")
    stop.add_argument("--run-id", default=None, metavar="ID",
                      help="Only stop the run with this id.")
    stop.add_argument("--now", action="store_true",
                      help="Stop at once (SIGTERM); the current batch is lost.")

    variants = subparsers.add_parser(
        "variants",
        help="List and remove a study's variant folders",
        description=(
            "Variant folders under _variants/ rerun the stages a parameter "
            "change affects while linking to the primary run's stores (CIP-002F)."
        ),
    )
    variants.add_argument("--root", default=".", metavar="DIR",
                          help="Primary study root (default: .).")
    variants.add_argument(
        "--variants-file",
        dest="variants_file",
        default="_data/10_multiverse/variants.yml",
        metavar="PATH",
        help="Variant declarations, relative to --root (default: %(default)s).",
    )
    variants.add_argument("--format", choices=["text", "json"], default="text",
                          help="Output format for list.")
    var_sub = variants.add_subparsers(dest="variants_command", metavar="ACTION")
    var_sub.add_parser(
        "list",
        help="Show each variant's first changed stage, mode, last run, state and whether it is current",
    )
    var_clean = var_sub.add_parser(
        "clean",
        help="Remove a variant folder (links are removed, not their targets)",
    )
    var_clean.add_argument("name", metavar="NAME", help="Variant to remove.")
    var_clean.add_argument("--yes", action="store_true",
                           help="Do not ask for confirmation.")

    choices = subparsers.add_parser(
        "choices",
        help="Show what a study's multiverse contains, and check it against the study",
        description=(
            "Read the study's choices.yml, count its branches and combinations, and "
            "list where variants.yml or a stage's parameters differ from it (CIP-0023).  "
            "Changes nothing.  Exits with 1 if there are differences and 2 if the file "
            "is missing or has a mistake."
        ),
    )
    choices.add_argument("--root", default=".", metavar="DIR",
                         help="Primary study root (default: .).")
    choices.add_argument(
        "--choices-file",
        dest="choices_file",
        default="_data/10_multiverse/choices.yml",
        metavar="PATH",
        help="Choices file, relative to --root (default: %(default)s).",
    )
    choices.add_argument(
        "--variants-file",
        dest="variants_file",
        default="_data/10_multiverse/variants.yml",
        metavar="PATH",
        help="Variant declarations, relative to --root (default: %(default)s).",
    )
    choices.add_argument("--format", choices=["text", "json"], default="text",
                         help="Output format.")

    status = subparsers.add_parser(
        "status",
        help="Show which results of each stage and branch are ready",
        description=(
            "Show the state of every stage in the primary run and in each variant, "
            "why it is not current, and any run in progress (CIP-0045).  Reads the "
            "study and changes nothing."
        ),
    )
    status.add_argument("--root", default=".", metavar="DIR",
                        help="Primary study root (default: .).")
    status.add_argument("--branch", default=None, metavar="NAME",
                        help="Show only this variant, or 'primary'.")
    status.add_argument(
        "--variants-file",
        dest="variants_file",
        default="_data/10_multiverse/variants.yml",
        metavar="PATH",
        help="Variant declarations, relative to --root (default: %(default)s).",
    )
    status.add_argument("--format", choices=["text", "json"], default="text",
                        help="Output format (default: %(default)s).")

    snap = subparsers.add_parser(
        "snapshot",
        help="Create, list, compare and restore copies of a study's stores",
        description=(
            "Snapshots are real copies of each stage's markdown, saved output "
            "stores and row records under _snapshots/ (CIP-0030).  referia run "
            "takes one automatically before each run and keeps the newest five; "
            "named snapshots are kept until removed by hand."
        ),
    )
    snap.add_argument(
        "--root",
        default=".",
        metavar="DIR",
        help="Study root holding the stage markdown files (default: .).",
    )
    snap.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format.",
    )
    snap_sub = snap.add_subparsers(dest="snapshot_command", metavar="ACTION")
    snap_create = snap_sub.add_parser("create", help="Take a named snapshot")
    snap_create.add_argument("name", metavar="NAME")
    snap_create.add_argument(
        "--to",
        default=None,
        metavar="STAGE",
        help="Snapshot this stage and its ancestors only (default: every stage).",
    )
    snap_sub.add_parser("list", help="List snapshots, oldest first")
    snap_diff = snap_sub.add_parser(
        "diff", help="Compare a snapshot's row counts, parameters and checks with now"
    )
    snap_diff.add_argument("name", metavar="NAME")
    snap_restore = snap_sub.add_parser(
        "restore", help="Put a snapshot's files back (snapshots the current state first)"
    )
    snap_restore.add_argument("name", metavar="NAME")

    provenance = subparsers.add_parser(
        "provenance",
        help="Show which settings made a stage's stored values",
        description=(
            "Read a stage's row records (_runs/records/<stage>.parquet) and "
            "count, for each field, the rows made with each combination of "
            "settings (CIP-0030).  Rows with a value but no record were made "
            "before records existed and are reported as unknown."
        ),
    )
    provenance.add_argument(
        "--root",
        default=".",
        metavar="DIR",
        help="Study root holding the stage markdown files (default: .).",
    )
    provenance.add_argument("stage", metavar="STAGE", help="Stage id (the stage file's name without .md).")
    provenance.add_argument(
        "--index",
        default=None,
        metavar="UNIT",
        help="Show the latest record for this row instead of counts.",
    )
    provenance.add_argument(
        "--field",
        default=None,
        metavar="FIELD",
        help="Only this field (default: every recorded or stored field).",
    )
    provenance.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output format.",
    )

    return parser


def main(argv=None):
    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "serve":
        _serve(args)
    elif args.command == "check":
        _check(args)
    elif args.command == "migrate":
        _migrate(args)
    elif args.command == "run":
        _run(args)
    elif args.command == "stop":
        _stop(args)
    elif args.command == "variants":
        _variants(args)
    elif args.command == "choices":
        _choices(args)
    elif args.command == "status":
        _status(args)
    elif args.command == "snapshot":
        _snapshot(args, parser)
    elif args.command == "provenance":
        _provenance(args)
    else:
        parser.print_help()
        sys.exit(1)


def _is_loopback_host(host: str) -> bool:
    """Whether binding to *host* is reachable from this machine only.

    The name is resolved in the way the server will resolve it, because some
    values that bind every interface do not look like it (``""`` and ``"0"``).
    Every address must be loopback.  A name that does not resolve is refused.
    """
    if not host:
        return False
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return bool(infos) and all(
            ipaddress.ip_address(info[4][0]).is_loopback for info in infos
        )
    except (OSError, ValueError):
        return False


def _serve(args):
    try:
        import uvicorn
    except ImportError:
        print(
            "uvicorn is required to run the web interface.  "
            "Install it with:  uv sync --group dev",
            file=sys.stderr,
        )
        sys.exit(1)

    # Validate mutually exclusive options
    if args.root is not None and args.directory is not None:
        print(
            "error: --root and --directory cannot be used together.\n"
            "  Use --root for multi-config (root-server) mode.\n"
            "  Use --directory for single-config mode.",
            file=sys.stderr,
        )
        sys.exit(1)

    compute_profile = getattr(args, "compute_profile", None)
    candidate_paths = getattr(args, "candidate_paths", None)
    if candidate_paths and compute_profile != "development":
        print(
            "error: --candidate-path requires --compute-profile development.",
            file=sys.stderr,
        )
        sys.exit(1)

    open_to_network = not _is_loopback_host(args.host)
    if open_to_network and not getattr(args, "insecure_no_auth", False):
        print(
            f"error: --host {args.host!r} is not a loopback address, and referia "
            "has no authentication.\n"
            "  Anyone who can reach this machine could read and change the reviews.\n"
            "  Use --host 127.0.0.1 (the default) to serve this machine only.\n"
            "  To let others in, keep that and put an authenticating reverse proxy "
            "in front.\n"
            "  Use --insecure-no-auth to serve openly anyway.",
            file=sys.stderr,
        )
        sys.exit(1)

    from referia.web.app import create_app

    if args.root is not None:
        try:
            app = create_app(
                root=args.root,
                urls=getattr(args, "urls", None),
                compute_profile=compute_profile,
                candidate_paths=candidate_paths,
                project_root=getattr(args, "project_root", None),
            )
        except (FileNotFoundError, NotADirectoryError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(1)
        except Exception as exc:
            from referia.config.permalinks import PermalinkCollisionError

            if isinstance(exc, PermalinkCollisionError):
                print(f"error: {exc}", file=sys.stderr)
                sys.exit(1)
            raise
        print(f"Starting referia root-server at http://{args.host}:{args.port}")
        print(f"  Root:   {args.root}")
        url_mode = getattr(app.state, "url_mode", "path")
        print(f"  URLs:   {url_mode}")
        if getattr(args, "project_root", None):
            print(f"  Project root: {args.project_root}")
        if compute_profile:
            print(f"  Compute profile: {compute_profile}")
        if app.state.candidate_paths:
            print(f"  Candidate paths: {', '.join(app.state.candidate_paths)}")
        if url_mode == "permalink":
            n = len(getattr(app.state, "permalink_tree", None) or {})
            print(f"  Permalink tree: {n} page(s)")
        else:
            print("  Any _referia.yml under the root is served at its relative path.")
    else:
        directory = args.directory if args.directory is not None else "."
        try:
            app = create_app(
                user_file=args.config,
                directory=directory,
                compute_profile=compute_profile,
                candidate_paths=candidate_paths,
                project_root=getattr(args, "project_root", None),
            )
        except (NotADirectoryError, ValueError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(1)
        print(f"Starting referia review interface at http://{args.host}:{args.port}")
        print(f"  Config:    {args.config}")
        print(f"  Directory: {directory}")
        if compute_profile:
            print(f"  Compute profile: {compute_profile}")
        if app.state.candidate_paths:
            print(f"  Candidate paths: {', '.join(app.state.candidate_paths)}")

    if open_to_network:
        warning = (
            f"Serving on {args.host!r} without authentication: anyone who can reach "
            "this machine can read and change the reviews."
        )
        print(f"warning: {warning}", file=sys.stderr)
        # Logged after create_app, which opens the server log.
        log.warning(warning)

    print("Press Ctrl+C to stop.")
    uvicorn.run(app, host=args.host, port=args.port)


def _check(args):
    """Implement ``referia check`` subcommand."""
    from referia.check import scan_configs, format_text, format_json

    results = scan_configs(args.root)
    errors = [r for r in results if not r["ok"]]

    if args.format == "json":
        print(format_json(results, args.root))
    else:
        if args.errors_only:
            for r in errors:
                loc = f":{r['line']}" if r["line"] is not None else ""
                err = (r["error"] or "").splitlines()[0]
                print(f"{r['path']}{loc}: [{r['category']}] {err}")
        else:
            print(format_text(results, args.root))

    sys.exit(1 if errors else 0)


def _provenance(args):
    """Implement ``referia provenance`` (CIP-0030 Part 1)."""
    import json

    from referia.assess.provenance import (
        ProvenanceError,
        format_index_records,
        format_provenance,
        index_records,
        stage_provenance,
    )

    try:
        if args.index is not None:
            records = index_records(args.root, args.stage, args.index, args.field)
            if args.format == "json":
                print(json.dumps({"index": args.index, "records": records}, indent=2, default=str))
            else:
                print(format_index_records(args.index, records))
        else:
            fields = [args.field] if args.field else None
            results = stage_provenance(args.root, args.stage, fields)
            if args.format == "json":
                print(json.dumps({"stage": args.stage, "fields": [r.to_dict() for r in results]}, indent=2, default=str))
            else:
                print(format_provenance(results) or f"{args.stage}: no records and no stored fields")
    except ProvenanceError as exc:
        print(f"referia provenance: {exc}", file=sys.stderr)
        sys.exit(2)
    sys.exit(0)


def _migrate(args):
    """Implement ``referia migrate`` subcommand."""
    if args.stamp_only:
        from referia.migrate import (
            apply_stamp,
            format_stamp_json,
            format_stamp_text,
            scan_for_stamp,
        )

        if args.in_place:
            print(
                "note: --in-place is ignored with --stamp-only "
                "(stamp always edits the original file).",
                file=sys.stderr,
            )

        planned = scan_for_stamp(args.root)
        results = apply_stamp(planned, write=args.write)
        if args.format == "json":
            print(format_stamp_json(results, args.root, write=args.write))
        else:
            print(format_stamp_text(results, args.root, write=args.write))
    else:
        from referia.migrate import (
            apply_rewrite,
            format_rewrite_json,
            format_rewrite_text,
            scan_for_rewrite,
        )

        planned = scan_for_rewrite(args.root)
        results = apply_rewrite(
            planned, write=args.write, in_place=args.in_place
        )
        if args.format == "json":
            print(
                format_rewrite_json(
                    results,
                    args.root,
                    write=args.write,
                    in_place=args.in_place,
                )
            )
        else:
            print(
                format_rewrite_text(
                    results,
                    args.root,
                    write=args.write,
                    in_place=args.in_place,
                )
            )

    errors = [r for r in results if r.get("action") == "error"]
    sys.exit(1 if errors else 0)


def _format_run_plan(plan) -> str:
    from referia.assess.runner import kept_rows_warning

    lines = [f"Study root: {plan.root}", f"Run date: {plan.run_date.isoformat()}"]
    for stage in plan.stages:
        if not stage.run:
            state = "missing output: " + ", ".join(stage.missing_outputs) if stage.missing_outputs else "saved"
            lines.append(f"  {stage.id}  (not run; {state})")
            continue
        if not stage.execute:
            lines.append(f"  {stage.id}  open and save (no execute list)")
            continue
        lines.append(f"  {stage.id}")
        if stage.error:
            lines.append(f"    rows not counted (inputs not ready): {stage.error}")
            if stage.uncounted_external:
                lines.append("    may call an external service  [external]")
            for field, names in stage.unknown_effects.items():
                lines.append(f"    {field}: effect unknown: {', '.join(names)}")
        lines += [f"    WARNING: {warning}" for warning in stage.compute_warnings]
        for btn in stage.buttons:
            ext = "  [external]" if btn.has_external_effect else ""
            if btn.unknown_effects:
                ext += f"  [effect unknown: {', '.join(btn.unknown_effects)}]"
            ticked = f", {btn.n_ticked_refresh} ticked for refresh" if btn.n_ticked_refresh else ""
            lines.append(
                f"    {btn.field}: {btn.n_to_run} of {btn.n_total} row(s) to run"
                f"{ticked}{f', {len(btn.to_clear)} to clear (input now empty)' if btn.to_clear else ''}{ext}"
            )
            if btn.kept:
                lines.append(f"    WARNING: {kept_rows_warning(btn.field, btn.kept)}")
        for field, names in stage.unregistered.items():
            lines.append(
                f"    WARNING: {field} calls {', '.join(names)}, not registered under "
                "the selected compute profile; every row would fail"
            )
    lines.append(f"Rows calling an external service: {plan.n_external_rows}")
    if plan.n_unknown_rows:
        lines.append(f"Rows whose effect is not known: {plan.n_unknown_rows}")
    if plan.uncounted_external_stages:
        lines.append(
            "Plus uncounted rows in: " + ", ".join(plan.uncounted_external_stages)
        )
    if plan.unregistered_functions:
        lines.append(
            "Unregistered compute functions in: " + ", ".join(plan.unregistered_functions)
            + ". Check --compute-profile and --candidate-path."
        )
    missing = plan.missing_ancestors
    if missing:
        lines.append("Cannot run: stages outside the run have no saved output: " + ", ".join(missing))
    return "\n".join(lines)


def _run_plan_json(plan) -> dict:
    return {
        "root": str(plan.root),
        "run_date": plan.run_date.isoformat(),
        "variant": (plan.variant or {}).get("name"),
        "n_external_rows": plan.n_external_rows,
        "n_unknown_rows": plan.n_unknown_rows,
        "unknown_effect_functions": plan.unknown_effect_functions,
        "uncounted_external_stages": plan.uncounted_external_stages,
        "missing_ancestors": plan.missing_ancestors,
        "unregistered_functions": plan.unregistered_functions,
        "stages": [
            {
                "id": s.id,
                "path": s.path,
                "run": s.run,
                "execute": s.execute,
                "missing_outputs": s.missing_outputs,
                "error": s.error,
                "compute_warnings": s.compute_warnings,
                "buttons": [
                    {
                        "field": b.field,
                        "n_total": b.n_total,
                        "n_to_run": b.n_to_run,
                        "n_ticked_refresh": b.n_ticked_refresh,
                        "n_skipped_filled": b.n_skipped_filled,
                        "n_empty_inputs": b.n_empty_inputs,
                        "n_to_clear": len(b.to_clear),
                        "n_kept": len(b.kept),
                        "external": b.has_external_effect,
                        "unknown_effects": list(b.unknown_effects),
                    }
                    for b in s.buttons
                ],
            }
            for s in plan.stages
        ],
    }


def _format_check_lines(checks) -> list[str]:
    """One line per check result: ``ok``/``FAILED``/``accepted`` and the measured value."""
    lines = []
    for c in checks:
        if c.get("passed"):
            status = "ok"
        elif c.get("accepted"):
            status = "accepted"
        else:
            status = "FAILED" if c.get("on_fail") == "stop" else "warning"
        line = f"check {c.get('name')}: {status}, {c.get('measure')} = {c.get('value')}"
        if c.get("problems"):
            line += " (" + "; ".join(c["problems"]) + ")"
        if c.get("accepted"):
            line += f" - {c['accepted']}"
        if c.get("note"):
            line += f" [{c['note']}]"
        lines.append(line)
    return lines


def _run_result_json(result) -> dict:
    return {
        "run_id": result.run_id,
        "state": result.state,
        "error": result.error,
        "accepted": result.accepted,
        "snapshot": result.snapshot,
        "stages": [
            {"id": s.id, "n_ok": s.n_ok, "n_fail": s.n_fail,
             "n_cleared": getattr(s, "n_cleared", 0), "warnings": getattr(s, "warnings", []),
             "executed": s.executed, "failures": s.failures,
             "failure_causes": getattr(s, "failure_causes", {}),
             "saved": s.saved, "checks": s.checks}
            for s in result.stages
        ],
    }


def _format_duration(seconds: float) -> str:
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    minutes, seconds = divmod(seconds, 60)
    if minutes < 60:
        return f"{minutes}m{seconds:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h{minutes:02d}m"


def _format_batch_progress(info, elapsed: float) -> str:
    """One progress line for a ``batch_finished`` event."""
    done = info["n_ok"] + info["n_fail"]
    total = info.get("n_total")
    head = f"{info['field']}: {done}" + (f"/{total}" if total else "")
    parts = [head, f"{info['n_fail']} failed"]
    if done and elapsed > 0:
        rate = done / elapsed
        parts.append(f"{rate * 60:.0f} rows/min")
        if total and total > done:
            parts.append(f"~{_format_duration((total - done) / rate)} left")
    return ", ".join(parts)


def _print_run_result(result) -> None:
    for s in result.stages:
        causes_by_field = getattr(s, "failure_causes", {}) or {}
        for field, rows in s.failures.items():
            print(f"  failed in {s.id}/{field}: {', '.join(rows)}")
            for cause in causes_by_field.get(field) or []:
                print(
                    f"    {cause['count']} failed: {cause['error']} "
                    f"(first: {cause['first']})"
                )
        for warning in getattr(s, "warnings", None) or []:
            print(f"  WARNING: {s.id}/{warning}")
    print(f"Run {result.run_id}: {result.state}" + (f" ({result.error})" if result.error else ""))
    if any(s.checks for s in result.stages):
        print("Accepted." if result.accepted else
              'Not accepted: pass --accept "NAME: reason" for each failed check you accept.')


def _external_what(n_rows: int, uncounted: list[str]) -> str:
    what = f"{n_rows} row(s)"
    if uncounted:
        what += " plus uncounted rows in " + ", ".join(uncounted)
    return what


def _run(args):
    """Implement ``referia run`` subcommand (CIP-002D; variants CIP-002F)."""
    import json

    from referia.util import dates

    # Taken once, so that every variant and stage has the same date (CIP-0046).
    run_date = args.run_date or dates.utc_today()

    from referia.assess.pipeline_run import PipelineRunError, execute_run, plan_run
    from referia.assess.runner import RunAlreadyActiveError
    from referia.assess.snapshots import SnapshotError
    from referia.assess.stage_checks import parse_accept
    from referia.assess.variants import (
        REUSED_STAGES_KEY,
        VariantError,
        prepare_variants,
        variant_freshness,
    )

    if args.candidate_paths and args.compute_profile != "development":
        print("error: --candidate-path requires --compute-profile development.", file=sys.stderr)
        sys.exit(1)
    try:
        accept = parse_accept(getattr(args, "accept", None))
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)

    variant = getattr(args, "variant", None)
    all_variants = getattr(args, "all_variants", False)
    multi = all_variants
    if all_variants and args.run_id:
        print("error: --run-id cannot be used with --all-variants.", file=sys.stderr)
        sys.exit(2)
    if variant or all_variants:
        try:
            roots = prepare_variants(
                args.root,
                None if all_variants or variant is None else [variant],
                variants_file=args.variants_file,
            )
        except VariantError as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(2)
        names = [r.name for r in roots]
        freshness = {name: variant_freshness(r) for r, name in zip(roots, names)}
    else:
        roots, names = [args.root], [None]
        freshness = {}

    def _plan(root):
        return plan_run(
            root,
            to=args.to,
            from_stage=args.from_stage,
            only=args.only,
            refresh=args.refresh,
            compute_profile=args.compute_profile,
            candidate_paths=args.candidate_paths,
            run_date=run_date,
        )

    plans = []
    for root, name in zip(roots, names):
        try:
            plans.append(_plan(root))
        except PipelineRunError as exc:
            prefix = f"variant {name}: " if name else ""
            print(f"error: {prefix}{exc}", file=sys.stderr)
            sys.exit(2)
    check_names = set().union(*(p.check_names for p in plans))
    unknown_accept = sorted(set(accept) - check_names)
    if unknown_accept:
        print(
            f"error: --accept names no check in this run: {', '.join(unknown_accept)}",
            file=sys.stderr,
        )
        sys.exit(2)

    n_external = sum(p.n_external_rows for p in plans)
    uncounted = [
        (f"{name}/{s}" if multi else s)
        for p, name in zip(plans, names) for s in p.uncounted_external_stages
    ]

    def _reused_here(plan):
        """``{stage: variant}`` this plan reuses from variants run earlier in this command."""
        reused = (plan.variant or {}).get(REUSED_STAGES_KEY) or {}
        return {sid: source for sid, source in reused.items() if multi and source in names}

    # Results still to come from a variant earlier in this run are not missing.
    missing = any(set(p.missing_ancestors) - set(_reused_here(p)) for p in plans)

    def _freshness_text(name):
        fresh = freshness.get(name)
        if not fresh or not fresh["changed"]:
            return ""
        label = "Out of date" if fresh["status"] == "out_of_date" else "Not run with these settings"
        line = f"{label}: {', '.join(fresh['changed'])}"
        if not args.refresh:
            line += "\n  pass --refresh to recompute rows already filled"
        return line + "\n"

    def _plan_text(plan, name):
        text = _freshness_text(name) + _format_run_plan(plan)
        sources = sorted(set(_reused_here(plan).values()))
        if sources:
            text += f"\nPlanned again after {', '.join(sources)}, whose results it reuses."
        return f"Variant {name}\n{text}" if multi else text

    def _freshness_json(name):
        fresh = freshness.get(name)
        if fresh is None:
            return {}
        return {"status": fresh["status"], "changed": fresh["changed"]}

    if args.dry_run:
        if args.format == "json":
            if multi:
                out = {
                    "variants": [
                        {"name": name, **_freshness_json(name), **_run_plan_json(p)}
                        for p, name in zip(plans, names)
                    ],
                    "n_external_rows": n_external,
                    "n_unknown_rows": sum(p.n_unknown_rows for p in plans),
                    "uncounted_external_stages": uncounted,
                }
            else:
                out = {**_freshness_json(names[0]), **_run_plan_json(plans[0])}
            print(json.dumps(out, indent=2))
        else:
            print("\n".join(_plan_text(p, n) for p, n in zip(plans, names)))
            if multi:
                print(f"Total rows calling an external service: {n_external}"
                      + (f" plus uncounted rows in {', '.join(uncounted)}" if uncounted else ""))
        sys.exit(1 if missing else 0)

    if args.format == "text":
        print("\n".join(_plan_text(p, n) for p, n in zip(plans, names)))
    if missing:
        sys.exit(2)
    if any(p.needs_confirmation for p in plans) and not args.yes:
        what = _external_what(n_external, uncounted)
        if multi:
            what += f" across {len(plans)} variants"
        if not sys.stdin.isatty():
            print(
                f"error: {what} would call an external service; pass --yes to confirm.",
                file=sys.stderr,
            )
            sys.exit(2)
        answer = input(f"Run external calls for {what}? [y/N] ")
        if answer.strip().lower() not in ("y", "yes"):
            print("Cancelled.")
            sys.exit(1)

    button_started_at: dict[str, float] = {}

    def _report(event, info):
        if args.format != "text":
            return
        if event == "stage_started":
            print(f"> {info['stage']}", flush=True)
        elif event == "button_started":
            button_started_at[info["field"]] = time.monotonic()
        elif event == "batch_finished" and getattr(args, "verbose", False):
            started = button_started_at.get(info["field"], time.monotonic())
            print(f"      {_format_batch_progress(info, time.monotonic() - started)}", flush=True)
            for cause in info.get("errors") or []:
                print(
                    f"        {cause['count']} failed: {cause['error']} (first: {cause['first']})",
                    flush=True,
                )
        elif event == "button_finished":
            cleared = f", {info['n_cleared']} cleared" if info.get("n_cleared") else ""
            print(f"    {info['field']}: {info['n_ok']} ok, {info['n_fail']} failed{cleared}", flush=True)
        elif event == "stage_saved":
            print(f"  saved {info['stage']}", flush=True)
        elif event == "stage_stopped":
            print(f"  stopped in {info['stage']}; rows done so far are saved", flush=True)
        elif event == "snapshot_taken" and info["snapshot"]:
            print(f"Snapshot {info['snapshot']}", flush=True)
        elif event == "checks_finished":
            for line in _format_check_lines(info["checks"]):
                print(f"    {line}", flush=True)

    def _stop_on_sigterm(_signum, _frame):
        raise KeyboardInterrupt("SIGTERM")

    try:
        previous_sigterm = signal.signal(signal.SIGTERM, _stop_on_sigterm)
    except ValueError:  # not the main thread
        previous_sigterm = None
    results = []
    try:
        for plan, name in zip(plans, names):
            if multi and args.format == "text":
                print(f"Variant {name}")
            try:
                sources = set(_reused_here(plan).values())
                failed = sorted(
                    n for n, r in results
                    if n is not None and n in sources and (r is None or not r.ok)
                )
                if failed:
                    raise PipelineRunError(
                        f"reuses {', '.join(failed)}, which did not finish"
                    )
                if sources and name is not None:
                    # Those variants have run since this one was planned.
                    prepare_variants(args.root, [name], variants_file=args.variants_file)
                    confirmed, plan = plan, _plan(plan.root)
                    more = plan.n_external_rows > confirmed.n_external_rows or (
                        set(plan.uncounted_external_stages)
                        - set(confirmed.uncounted_external_stages)
                    )
                    if more and not args.yes:
                        what = _external_what(
                            plan.n_external_rows, plan.uncounted_external_stages
                        )
                        raise PipelineRunError(
                            f"now that {', '.join(sorted(sources))} has run, {what} would "
                            "call an external service, more than was confirmed; run this "
                            "variant again to confirm it"
                        )
                result = execute_run(
                    plan,
                    allow_partial=args.allow_partial,
                    entry_point=args.entry_point,
                    run_id=args.run_id,
                    launched_by=args.launched_by,
                    compute_profile=args.compute_profile,
                    candidate_paths=args.candidate_paths,
                    on_event=_report,
                    accept={k: v for k, v in accept.items() if k in plan.check_names},
                    snapshot=getattr(args, "snapshot", True),
                )
            except (PipelineRunError, RunAlreadyActiveError, SnapshotError, VariantError) as exc:
                prefix = f"variant {name}: " if name else ""
                print(f"error: {prefix}{exc}", file=sys.stderr)
                if not multi or not args.allow_partial:
                    sys.exit(2)
                results.append((name, None))
                continue
            results.append((name, result))
            if name is not None:
                freshness[name] = variant_freshness(plan.root)
            if args.format == "text":
                _print_run_result(result)
                if name is not None:
                    fresh = freshness[name]
                    status = fresh["status"].replace("_", " ")
                    print(f"Variant {name} is {status}"
                          + (f": {', '.join(fresh['changed'])}" if fresh["changed"] else ""))
            if result.state == "stopped":
                break
            if multi and not result.ok and not args.allow_partial:
                if args.format == "text":
                    print(f"Stopped after variant {name}; pass --allow-partial to run the rest.")
                break
    except KeyboardInterrupt:
        print("Run stopped.", file=sys.stderr)
        sys.exit(130)
    finally:
        if previous_sigterm is not None:
            signal.signal(signal.SIGTERM, previous_sigterm)

    if args.format == "json":
        if multi:
            out = {"variants": [
                {"name": name, **(_run_result_json(r) if r is not None else {"state": "error"}),
                 **_freshness_json(name)}
                for name, r in results
            ]}
        else:
            out = {**_run_result_json(results[0][1]), **_freshness_json(names[0])}
        print(json.dumps(out, indent=2, default=str))
    if any(r is not None and r.state == "stopped" for _, r in results):
        print("Run stopped after batch.", file=sys.stderr)
        sys.exit(130)
    ok = len(results) == len(plans) and all(r is not None and r.ok for _, r in results)
    sys.exit(0 if ok else 1)


def _stop(args):
    """Implement ``referia stop`` (CIP-0031): ask the active run to stop."""
    from referia.assess.runner import RunNotActiveError, request_run_stop, stop_run_now

    if args.now:
        if not stop_run_now(args.root, run_id=args.run_id, source="cli"):
            print(f"error: no matching run is active under {args.root}.", file=sys.stderr)
            sys.exit(2)
        print("Asked the run to stop now; the current batch is lost.")
        sys.exit(0)
    try:
        request = request_run_stop(args.root, run_id=args.run_id, source="cli")
    except RunNotActiveError as exc:
        print(f"error: {exc}.", file=sys.stderr)
        sys.exit(2)
    if request.get("mode") == "now":
        print(f"Run {request['run_id']} is already stopping now.")
    else:
        print(f"Asked run {request['run_id']} to stop after its current batch.")
    sys.exit(0)


def _variants(args):
    """Implement ``referia variants`` subcommand (CIP-002F)."""
    import json

    from referia.assess.variants import (
        VariantError,
        remove_variant_folder,
        variant_folder,
        variant_statuses,
    )

    if args.variants_command == "list":
        try:
            entries = variant_statuses(args.root, variants_file=args.variants_file)
        except VariantError as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(2)
        if args.format == "json":
            print(json.dumps(entries, indent=2, default=str))
            return
        if not entries:
            print("No variants declared.")
            return
        for e in entries:
            last = e["last_run"]
            when = f"{last['run_id']} ({last['started_at']})" if last else "-"
            note = "" if e["declared"] else "  [no longer declared]"
            print(
                f"{e['name']}  from {e['first_changed_stage'] or '-'}  "
                f"mode {e['mode'] or '-'}  last run {when}  {e['state']}  "
                f"{e['status'].replace('_', ' ')}{note}"
            )
            if e["changed"]:
                print(f"    changed: {', '.join(e['changed'])}")
            by_source: dict[str, list[str]] = {}
            for sid, name in e["reused"].items():
                by_source.setdefault(name, []).append(sid)
            for name, sids in by_source.items():
                if name:
                    print(f"    reused: {', '.join(sids)} from {name}")
        return

    if args.variants_command == "clean":
        try:
            folder = variant_folder(args.root, args.name)
        except VariantError as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(2)
        if not args.yes:
            if not sys.stdin.isatty():
                print(f"error: pass --yes to remove {folder}.", file=sys.stderr)
                sys.exit(2)
            answer = input(f"Remove {folder}? Links are removed, not their targets. [y/N] ")
            if answer.strip().lower() not in ("y", "yes"):
                print("Cancelled.")
                sys.exit(1)
        try:
            removed = remove_variant_folder(args.root, args.name)
        except VariantError as exc:
            print(f"error: {exc}", file=sys.stderr)
            sys.exit(2)
        print(f"Removed {removed}")
        return

    print("error: choose a variants command: list, clean", file=sys.stderr)
    sys.exit(2)


def _choices(args):
    """Implement ``referia choices`` (CIP-0023, Phase 3)."""
    import json

    from referia.assess.choices import ChoicesError, compare_choices
    from referia.assess.variants import VariantError

    try:
        found = compare_choices(
            args.root, choices_file=args.choices_file, variants_file=args.variants_file
        )
    except (ChoicesError, VariantError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
    if args.format == "json":
        print(json.dumps(found, indent=2, default=str))
    else:
        names = [b["name"] for b in found["branches"]]
        print(f"{len(names)} branches: {', '.join(names)}")
        for name, size in found["products"].items():
            notes = [
                f"{size[key]:,} {text}"
                for key, text in (("repeats", "repeats not counted"), ("left_out", "left out"))
                if size[key]
            ]
            print(
                f"{name}: {size['combinations']:,} combinations, {size['results']:,} results"
                + (f" ({', '.join(notes)})" if notes else "")
            )
        for rule in found["excluded"]:
            where = ", ".join(f"{k} = {v}" for k, v in rule["where"].items())
            scope = f" from {rule['product']}" if rule["product"] else ""
            print(f"left out{scope}: {where} ({rule['reason']})")
        print()
        if found["agrees"]:
            print("The study's variants and parameters match these choices.")
        for difference in found["differences"]:
            print(f"differs: {difference['text']}")
    if not found["agrees"]:
        sys.exit(1)


def _status(args):
    """Implement ``referia status`` (CIP-0045)."""
    import json

    import yaml

    from referia.assess.pipeline_state import pipeline_state
    from referia.assess.variants import VariantError

    try:
        state = pipeline_state(args.root, variants_file=args.variants_file)
    except (VariantError, OSError, yaml.YAMLError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)
    if args.branch is not None:
        names = [b["name"] for b in state["branches"]]
        if args.branch not in names:
            print(f"error: no branch {args.branch!r}; there are {', '.join(names)}",
                  file=sys.stderr)
            sys.exit(2)
        for key, field in (("branches", "name"), ("runs", "branch")):
            state[key] = [x for x in state[key] if x[field] == args.branch]
    if args.format == "json":
        print(json.dumps(state, indent=2, default=str))
    else:
        print(_format_status(state, shutil.get_terminal_size((200, 24)).columns))


def _format_status(state, width) -> str:
    """The grid of states, then runs in progress and the reasons behind the states."""
    from referia.assess.pipeline_state import STATE_LABELS, rerun_command

    def label(cell):
        progress = cell["progress"] or {}
        if cell["state"] == "running" and progress.get("n_total"):
            done = progress.get("n_ok", 0) + progress.get("n_fail", 0)
            return f"{100 * done // progress['n_total']}%"
        return STATE_LABELS[cell["state"]]

    branches = state["branches"]
    first = ["Branch", *(b["name"] for b in branches)]
    blocks: list[list[list[str]]] = [[first]]
    used = indent = max(map(len, first))
    for stage in state["stages"]:
        column = [stage["id"], *(label(b["cells"][stage["id"]]) for b in branches)]
        size = 2 + max(map(len, column))
        if used + size > width and len(blocks[-1]) > 1:
            blocks.append([first])
            used = indent
        blocks[-1].append(column)
        used += size
    parts = []
    for block in blocks:
        sizes = [max(map(len, column)) for column in block]
        parts.append("\n".join(
            "  ".join(text.ljust(size) for text, size in zip(row, sizes)).rstrip()
            for row in zip(*block)
        ))

    runs = []
    for run in state["runs"]:
        ended = run["state"] == "ended_unexpectedly"
        line = f"{'Ended unexpectedly' if ended else 'Running'}: {run['branch']}"
        if run["current_stage"]:
            line += f", {run['current_stage']}"
        progress = run["progress"] or {}
        if progress.get("n_total"):
            done = progress.get("n_ok", 0) + progress.get("n_fail", 0)
            line += f", {done} of {progress['n_total']} rows"
        if progress.get("n_fail"):
            line += f", {progress['n_fail']} failed"
        runs.append(f"{line}  ({run['run_id']})")
    problems = [f"Problem: {p}" for p in state["problems"]]
    problems += [f"Problem in {b['name']}: {b['problem']}" for b in branches if b["problem"]]

    reasons, rerun = [], []
    for branch in branches:
        for sid, cell in branch["cells"].items():
            if cell["reasons"] and cell["state"] != "not_applicable":
                words = {"upstream_out_of_date": "upstream out of date"}.get(
                    cell["state"], STATE_LABELS[cell["state"]]
                )
                reasons.append(f"{branch['name']}/{sid}  {words}: {'; '.join(cell['reasons'])}")
        advice = rerun_command(branch)
        if advice:
            rerun.append(": ".join(advice))
    parts += ["\n".join(lines) for lines in (runs, problems, reasons, rerun) if lines]
    return "\n\n".join(parts)


def _format_snapshot_diff(diff) -> str:
    lines = [f"Snapshot {diff['name']} ({diff.get('kind')}, {diff.get('created')})"]
    for stage in diff["stages"]:
        lines.append(f"{stage['id']}:")
        for f in stage["files"]:
            rows = ""
            if "rows_then" in f:
                rows = f"  rows {f['rows_then']} -> {f['rows_now']}"
            lines.append(f"  {f['path']}: {f['status']}{rows}")
        for p in stage["parameters"]:
            lines.append(f"  parameter {p['key']}: {p['then']!r} -> {p['now']!r}")
        for c in stage["checks"]:
            if c.get("name") is None:
                lines.append(f"  checks: {c['error']}")
                continue
            note = "".join(
                f" ({key.split('_')[0]}: {c[key]})" for key in ("then_error", "now_error") if key in c
            )
            lines.append(f"  check {c['name']}: {c['then']!r} -> {c['now']!r}{note}")
    return "\n".join(lines)


def _snapshot(args, parser):
    """Implement ``referia snapshot`` (CIP-0030 Part 2)."""
    import json

    from referia.assess.pipeline_run import PipelineRunError, plan_run
    from referia.assess.runner import RunAlreadyActiveError, acquire_run_lock
    from referia.assess.snapshots import (
        SnapshotError,
        create_snapshot,
        diff_snapshot,
        list_snapshots,
        restore_snapshot,
        snapshot_stages,
    )

    as_json = args.format == "json"
    try:
        if args.snapshot_command == "create":
            stage_ids = None
            if args.to is not None:
                plan = plan_run(args.root, to=args.to, count_rows=False)
                stage_ids = [s.id for s in plan.stages]
            files = snapshot_stages(args.root, stage_ids)
            lock = acquire_run_lock(args.root, stages=list(files), entry_point="cli")
            try:
                made = create_snapshot(args.root, files, name=args.name, run_id=lock.run_id)
            except BaseException as exc:
                lock.release(state="failed", error=f"{type(exc).__name__}: {exc}")
                raise
            lock.release(state="completed")
            if made is None:
                print("error: no stage has saved output to snapshot.", file=sys.stderr)
                sys.exit(1)
            out = {
                "name": made.name,
                "path": str(made.path),
                "files": made.n_files,
                "copied": made.n_copied,
                "bytes_copied": made.bytes_copied,
            }
            print(json.dumps(out, indent=2) if as_json else
                  f"Snapshot {made.name}: {made.n_files} file(s), {made.n_copied} copied")
        elif args.snapshot_command == "list":
            snaps = list_snapshots(args.root)
            if as_json:
                print(json.dumps(
                    [{k: s.get(k) for k in ("name", "kind", "reason", "created", "run_id", "stages")}
                     | {"files": len(s.get("files") or [])} for s in snaps],
                    indent=2,
                    default=str,
                ))
            elif not snaps:
                print("No snapshots.")
            else:
                for s in snaps:
                    print(
                        f"{s['name']}  {s.get('kind')}  {s.get('created')}  "
                        f"{', '.join(s.get('stages') or [])}"
                    )
        elif args.snapshot_command == "diff":
            diff = diff_snapshot(args.root, args.name)
            print(json.dumps(diff, indent=2, default=str) if as_json else _format_snapshot_diff(diff))
        elif args.snapshot_command == "restore":
            out = restore_snapshot(args.root, args.name)
            if as_json:
                print(json.dumps(out, indent=2))
            else:
                if out["before"]:
                    print(f"Current state saved as {out['before']}")
                print(f"Restored {len(out['restored'])} file(s) from {out['name']}"
                      + (f", removed {len(out['removed'])}" if out["removed"] else ""))
        else:
            parser.parse_args(["snapshot", "--help"])
    except (SnapshotError, PipelineRunError, RunAlreadyActiveError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
