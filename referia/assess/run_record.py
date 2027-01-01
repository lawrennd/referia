"""Run summaries: ``_runs/<run_id>/run.yml`` for every run (CIP-0030 Part 1).

A :class:`RunRecord` describes one run: when it started and finished, its
final state, the date its flows were given (CIP-0046), where it came from (``command``, ``RunButton`` or ``page``), who
launched it (CIP-0038), the study's git state, the package versions, the
options, each stage's parameters as loaded, and row counts for each button.

The summary holds counts and settings only. It never holds row values,
extracted phrases, source text, index keys or API keys. The study, stages and
primary study are named by relative paths, so that a record can be shared and
still leads to the same files in another copy of the study.
"""

from __future__ import annotations

import importlib.metadata
import json
import logging
import os
import re
import secrets
import subprocess
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Sequence

import yaml

from referia.identity import local_identity

log = logging.getLogger(__name__)

RUNS_DIRNAME = "_runs"
RUN_SUMMARY_FILENAME = "run.yml"
RECORDED_PACKAGES = ("referia", "lynguine", "vongole")

SOURCE_COMMAND = "command"
SOURCE_RUN_BUTTON = "RunButton"
SOURCE_PAGE = "page"

_ENTRY_POINT_SOURCES = {"cli": SOURCE_COMMAND, "web": SOURCE_RUN_BUTTON, "page": SOURCE_PAGE}
_SECRET_KEY = re.compile(r"key|secret|token|password", re.IGNORECASE)
_UNSAFE_ID_CHARS = re.compile(r"[^A-Za-z0-9._-]")
_GIT_TIMEOUT_S = 5


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_run_id() -> str:
    """Return a fresh run id; unique across presses in the same second and process."""
    now = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run-{now}-{os.getpid()}-{secrets.token_hex(2)}"


def source_for_entry_point(entry_point: str) -> str:
    """Map a runner entry point (``cli``, ``web``, ``page``) to a run.yml ``source``."""
    return _ENTRY_POINT_SOURCES.get(str(entry_point), str(entry_point))


def run_summary_path(study_root: str | Path, run_id: str) -> Path:
    safe = _UNSAFE_ID_CHARS.sub("_", str(run_id)).lstrip(".") or "run"
    return Path(study_root).expanduser().resolve() / RUNS_DIRNAME / safe / RUN_SUMMARY_FILENAME


def iter_run_summaries(study_root: str | Path, *, read: Callable[[Path], Any] | None = None):
    """Yield each readable ``run.yml`` under *study_root*, with ``_written_ns`` added.

    *read* parses a file in place of the default, for a caller that keeps
    what it has already read.
    """
    runs = Path(study_root) / RUNS_DIRNAME
    if not runs.is_dir():
        return
    for path in runs.glob(f"*/{RUN_SUMMARY_FILENAME}"):
        try:
            data = read(path) if read else yaml.safe_load(path.read_text(encoding="utf-8"))
            written = path.stat().st_mtime_ns
        except (OSError, yaml.YAMLError):
            continue
        if isinstance(data, dict):
            yield {**data, "_written_ns": written}


def run_started_key(data: Mapping[str, Any]) -> tuple[str, int, str]:
    """Sort key ordering run summaries by when they started."""
    # started_at is to the second; when the summary was last written orders
    # runs that started in the same second.
    return (
        str(data.get("started_at") or ""),
        int(data.get("_written_ns") or 0),
        str(data.get("run_id") or ""),
    )


def run_launchers(study_root: str | Path, run_ids: Iterable[str]) -> dict[str, str]:
    """Who launched each of *run_ids*, leaving out runs that do not say.

    Runs made before CIP-0038, and runs whose summary is missing or
    unreadable, are left out rather than guessed.
    """
    out: dict[str, str] = {}
    for run_id in {str(r) for r in run_ids if r}:
        record = RunRecord.load(study_root, run_id)
        launcher = record.data.get("launched_by") if record is not None else None
        if launcher:
            out[run_id] = str(launcher)
    return out


def stage_run_dates(
    study_root: str | Path, stage_id: str, run_ids: Iterable[str]
) -> dict[str, str]:
    """The date *stage_id* used in each of *run_ids*, leaving out runs that do not say.

    That is the stage's own date if its flow sets one, or else the run's. It is
    not guessed from when the run started.
    """
    out: dict[str, str] = {}
    for run_id in {str(r) for r in run_ids if r}:
        record = RunRecord.load(study_root, run_id)
        if record is None:
            continue
        stages = record.data.get("stages") or []
        own = next((s.get("run_date") for s in stages if s.get("id") == stage_id), None)
        used = own or record.data.get("run_date")
        if used:
            out[run_id] = str(used)
    return out


def latest_run_summary(study_root: str | Path) -> dict[str, Any] | None:
    """The summary of the most recently started run under *study_root*, or ``None``."""
    return max(iter_run_summaries(study_root), key=run_started_key, default=None)


def _git(cwd: Path, *args: str) -> str | None:
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return proc.stdout


def study_git_state(root: str | Path) -> tuple[str | None, bool | None]:
    """Return ``(commit, dirty)`` for the study at *root*; ``(None, None)`` outside git."""
    cwd = Path(root).expanduser()
    head = _git(cwd, "rev-parse", "HEAD")
    if head is None:
        return None, None
    status = _git(cwd, "status", "--porcelain")
    dirty = None if status is None else bool(status.strip())
    return head.strip() or None, dirty


def study_repo_path(root: str | Path) -> str | None:
    """Path of *root* within its git repository (``.`` at the top); ``None`` outside git."""
    prefix = _git(Path(root).expanduser(), "rev-parse", "--show-prefix")
    if prefix is None:
        return None
    return prefix.rstrip("\r\n").rstrip("/") or "."


def _path_in_study(path: str | Path, study_root: Path) -> str | None:
    """*path* relative to the resolved *study_root*, or ``None`` when it is outside.

    Links are not followed: a variant's stage files are links into the
    primary study, but belong to the variant.
    """
    full = Path(os.path.abspath(study_root / Path(path).expanduser()))
    for parent in full.parents:
        if parent == study_root or parent.resolve() == study_root:
            return full.relative_to(parent).as_posix()
    return None


def _folder_pattern(folder: Path) -> re.Pattern[str] | None:
    """Match *folder* in text, but not a longer name that starts the same way."""
    if folder == folder.parent:  # the top of the disk is in every path
        return None
    return re.compile(re.escape(str(folder)) + r"(?![\w-]|\.\w)(?P<sep>[/\\]?)")


def _package_dir(name: str) -> Path | None:
    try:
        module = __import__(name)
    except Exception:
        return None
    path = getattr(module, "__file__", None)
    return Path(path).resolve().parent if path else None


def package_info(name: str) -> dict[str, Any] | None:
    """Version of *name*, plus its commit when it was installed from source.

    A commit is recorded when ``direct_url.json`` names a VCS commit, or when
    it names a local directory install whose imported source is a git checkout.
    Wheel installs record no commit. Returns ``None`` when *name* is not installed.
    """
    try:
        dist = importlib.metadata.distribution(name)
    except importlib.metadata.PackageNotFoundError:
        return None
    info: dict[str, Any] = {"version": dist.version}
    raw = None
    try:
        raw = dist.read_text("direct_url.json")
    except Exception:
        raw = None
    if not raw:
        return info
    try:
        direct = json.loads(raw)
    except ValueError:
        return info
    vcs = direct.get("vcs_info") if isinstance(direct, dict) else None
    if isinstance(vcs, dict) and vcs.get("commit_id"):
        info["commit"] = str(vcs["commit_id"])
    elif isinstance(direct, dict) and "dir_info" in direct:
        pkg_dir = _package_dir(name)
        head = _git(pkg_dir, "rev-parse", "HEAD") if pkg_dir is not None else None
        if head and head.strip():
            info["commit"] = head.strip()
    return info


def _plain(value: Any) -> Any:
    """Convert *value* to something ``yaml.safe_dump`` writes as a scalar or list."""
    if value is None or type(value) in (bool, int, float, str):
        return value
    # NumPy's float64 and str_ subclass float and str, but safe_dump refuses them.
    for base in (bool, int, float, str):
        if isinstance(value, base):
            return base(value)
    if hasattr(value, "item") and callable(value.item):
        try:
            return _plain(value.item())
        except (TypeError, ValueError):
            pass
    if hasattr(value, "tolist") and callable(value.tolist):
        return _plain(value.tolist())
    if isinstance(value, Mapping):
        return {str(k): _plain(v) for k, v in value.items() if not _SECRET_KEY.search(str(k))}
    if isinstance(value, (list, tuple, set)):
        return [_plain(v) for v in value]
    return str(value)


def stage_parameters(reviewer: Any) -> dict[str, Any]:
    """The stage's ``parameters`` source as loaded, with secret-like keys dropped."""
    data = getattr(reviewer, "_data", None)
    if data is None:
        return {}
    colspecs = getattr(data, "colspecs", None) or getattr(data, "_colspecs", None) or {}
    cols = list(colspecs.get("parameters", []) or [])
    out: dict[str, Any] = {}
    store = getattr(data, "_d", {}) or {}
    series = store.get("parameters") if hasattr(store, "get") else None
    for col in cols:
        name = str(col)
        if _SECRET_KEY.search(name):
            continue
        try:
            if series is not None and col in series.index:
                value = series[col]
            else:
                value = data.get_value_column(col)
        except Exception:
            continue
        out[name] = _plain(value)
    return out


class RunRecord:
    """Writes and updates ``_runs/<run_id>/run.yml`` for one run."""

    def __init__(
        self,
        study_root: str | Path,
        run_id: str,
        source: str,
        *,
        options: Mapping[str, Any] | None = None,
        launched_by: str | None = None,
        run_date: date | None = None,
    ) -> None:
        """*launched_by* defaults to the local identity of this process.

        *run_date* is the date that the flows were given (CIP-0046).
        """
        self.study_root = Path(study_root).expanduser().resolve()
        self.primary_root: Path | None = None
        self.run_id = str(run_id)
        self.path = run_summary_path(self.study_root, self.run_id)
        commit, dirty = study_git_state(self.study_root)
        self.data: dict[str, Any] = {
            "run_id": self.run_id,
            "source": str(source),
            "launched_by": launched_by or local_identity(),
            "state": "running",
            "started_at": _utc_now(),
            "run_date": run_date.isoformat() if run_date is not None else None,
            "finished_at": None,
            "last_updated_at": None,
            "error": None,
            "study": {
                "root": study_repo_path(self.study_root),
                "commit": commit,
                "dirty": dirty,
            },
            "packages": {name: package_info(name) for name in RECORDED_PACKAGES},
            "variant": None,
            "accepted": None,
            "snapshot": None,
            "options": {str(k): _plain(v) for k, v in (options or {}).items()},
            "stages": [],
        }

    @classmethod
    def start(
        cls,
        study_root: str | Path,
        source: str,
        run_id: str | None = None,
        *,
        options: Mapping[str, Any] | None = None,
        launched_by: str | None = None,
        run_date: date | None = None,
    ) -> RunRecord:
        record = cls(
            study_root, run_id or new_run_id(), source, options=options, launched_by=launched_by,
            run_date=run_date,
        )
        record.write()
        return record

    @classmethod
    def load(cls, study_root: str | Path, run_id: str) -> RunRecord | None:
        """Reopen an existing summary (used by page populate-all chains)."""
        path = run_summary_path(study_root, run_id)
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError):
            return None
        if not isinstance(data, dict):
            return None
        record = cls.__new__(cls)
        record.study_root = Path(study_root).expanduser().resolve()
        record.primary_root = None
        record.run_id = str(run_id)
        record.path = path
        record.data = data
        return record

    @property
    def state(self) -> str:
        return str(self.data.get("state"))

    def set_variant(self, name: str, primary_root: str | Path) -> None:
        """Say that this is a run of variant *name* of the study at *primary_root*."""
        primary = Path(primary_root).expanduser().resolve()
        self.primary_root = primary
        self.data["variant"] = name
        self.data["primary_root"] = (
            Path(os.path.relpath(primary, self.study_root)).as_posix()
            if self.study_root.is_relative_to(primary)
            else None
        )

    def shareable_text(self, text: str) -> str:
        """*text* without the full paths of the study, its primary or the home folder.

        Paths in the study become relative to it, and the others start with
        ``<primary>`` or ``~``. Other full paths are left as they are.
        """
        folders = {self.study_root: "<study>"}
        if self.primary_root is not None:
            folders.setdefault(self.primary_root, "<primary>")
        try:
            home = Path.home()
        except RuntimeError:
            pass
        else:
            folders.setdefault(home, "~")
            folders.setdefault(home.resolve(), "~")
        text = str(text)
        for folder in sorted(folders, key=lambda f: len(str(f)), reverse=True):
            pattern = _folder_pattern(folder)
            if pattern is None:
                continue
            label = folders[folder]

            def _short(match: re.Match[str], label: str = label) -> str:
                if label == "<study>" and match["sep"]:
                    return ""
                return label + match["sep"]

            text = pattern.sub(_short, text)
        return text

    def _stage(self, stage_id: str) -> dict[str, Any]:
        sid = str(stage_id)
        for entry in self.data["stages"]:
            if entry.get("id") == sid:
                return entry
        entry = {"id": sid, "path": None, "saved": False, "parameters": {}, "buttons": []}
        self.data["stages"].append(entry)
        return entry

    def stage_started(self, stage_id: str, path: str | Path | None = None, *, write: bool = True) -> None:
        """Record the stage's file; one outside the study is recorded by name only."""
        entry = self._stage(stage_id)
        if path is not None:
            relative = _path_in_study(path, self.study_root)
            entry["path"] = relative or Path(path).name
            if relative is None:
                entry["outside_study"] = True
        if write:
            self.write()

    def stage_parameters(self, stage_id: str, reviewer: Any, *, write: bool = True) -> None:
        self._stage(stage_id)["parameters"] = stage_parameters(reviewer)
        if write:
            self.write()

    def stage_run_date(self, stage_id: str, reviewer: Any, *, write: bool = True) -> None:
        """Record the stage's own date, if its flow sets one in place of the run's."""
        compute = getattr(getattr(reviewer, "_data", None), "compute", None)
        own = getattr(compute, "flow_run_date", None)
        if own is not None:
            self._stage(stage_id)["run_date"] = own.isoformat()
            if write:
                self.write()

    def stage_code(self, stage_id: str, reviewer: Any, *, write: bool = True) -> dict[str, str]:
        """Record the study's own code behind the stage; return its files' digests."""
        from referia.assess.study_code import all_files, code_in_use, code_record

        code = code_in_use(reviewer)
        if code:
            self._stage(stage_id)["code"] = code_record(code)
            if write:
                self.write()
        return all_files(code)

    def stage_compute(
        self,
        stage_id: str,
        *,
        failed: int = 0,
        emptied: int = 0,
        errors: Sequence[Mapping[str, Any]] = (),
        left_out: Sequence[str] = (),
    ) -> None:
        """Record what the top-level ``compute:`` could not do before the first button.

        *failed* records raised an error, and *emptied* ones stored an empty
        value instead. *left_out* are functions not run for every record.
        """
        entry = self._stage(stage_id).setdefault("compute", {})
        found = {
            "rows_failed": int(failed), "rows_emptied": int(emptied),
            "errors": [_plain(dict(e)) for e in errors], "left_out": [str(n) for n in left_out],
        }
        entry.update({key: value for key, value in found.items() if value})
        self.write()

    def button_counts(
        self,
        stage_id: str,
        field: str,
        *,
        total: int | None = None,
        run: int | None = None,
        ok: int = 0,
        failed: int = 0,
        skipped: int = 0,
        cleared: int = 0,
        kept: int = 0,
        still_marked: int = 0,
        add: bool = False,
        errors: list | None = None,
        write: bool = True,
    ) -> None:
        """Set (or with *add*, increase) the row counts for one button.

        *cleared* rows had their result emptied because their input is empty.
        *kept* rows have a result and no input, and *still_marked* rows are
        marked out of date after the run. Each is written when it is not zero.

        *errors* is the grouped failure-cause list from
        :func:`referia.assess.pipeline_run.failure_causes` (CIP-0034).
        """
        buttons = self._stage(stage_id)["buttons"]
        button = next((b for b in buttons if b.get("field") == str(field)), None)
        if button is None:
            button: dict[str, Any] = {"field": str(field), "rows_total": None, "rows_run": 0,
                      "rows_ok": 0, "rows_failed": 0, "rows_skipped": 0}
            buttons.append(button)
        if add:
            button["rows_ok"] = int(button.get("rows_ok") or 0) + int(ok)
            button["rows_failed"] = int(button.get("rows_failed") or 0) + int(failed)
            button["rows_skipped"] = int(button.get("rows_skipped") or 0) + int(skipped)
        else:
            button["rows_ok"] = int(ok)
            button["rows_failed"] = int(failed)
            button["rows_skipped"] = int(skipped)
        for key, count in (
            ("rows_cleared", cleared), ("rows_kept", kept), ("rows_still_marked", still_marked)
        ):
            count = int(count) + (int(button.get(key) or 0) if add else 0)
            if count:
                button[key] = count
            else:
                button.pop(key, None)
        if run is None:
            button["rows_run"] = button["rows_ok"] + button["rows_failed"]
        else:
            button["rows_run"] = int(run)
        if total is not None:
            button["rows_total"] = int(total)
        if errors is not None:
            button["errors"] = [
                {**e, "error": self.shareable_text(e["error"])} if "error" in e else e
                for e in errors
            ]
        if write:
            self.write()

    def stage_saved(self, stage_id: str, *, write: bool = True) -> None:
        self._stage(stage_id)["saved"] = True
        if write:
            self.write()

    def stage_checks(self, stage_id: str, results: Sequence[Mapping[str, Any]], *, write: bool = True) -> None:
        """Record a stage's check results (CIP-0030 Part 3)."""
        entries = [_plain(dict(r)) for r in results]
        for entry in entries:
            if entry.get("problems"):
                entry["problems"] = [self.shareable_text(p) for p in entry["problems"]]
        self._stage(stage_id)["checks"] = entries
        if write:
            self.write()

    def check_results(self) -> list[dict[str, Any]]:
        return [c for s in self.data.get("stages") or [] for c in s.get("checks") or []]

    def finish(self, state: str, error: str | None = None) -> None:
        """Close the run. A completed run whose checks all pass or have a reason is accepted."""
        self.data["accepted"] = str(state) == "completed" and all(
            c.get("passed") or c.get("accepted") for c in self.check_results()
        )
        self.data["state"] = str(state)
        self.data["finished_at"] = _utc_now()
        if error:
            self.data["error"] = self.shareable_text(error)
        self.write()

    def write(self) -> None:
        """Rewrite run.yml atomically; a failed write is logged, never raised."""
        self.data["last_updated_at"] = _utc_now()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.parent / f".{self.path.name}.{os.getpid()}.{time.time_ns()}.tmp"
            tmp.write_text(yaml.safe_dump(self.data, sort_keys=False), encoding="utf-8")
            os.replace(tmp, self.path)
        except (OSError, yaml.YAMLError) as exc:
            log.warning("Could not write run summary %s: %s", self.path, exc)
