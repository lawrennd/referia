"""The move check finds code and comments lost when modules are split (CIP-0040)."""

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).parent.parent / "scripts" / "check_moved_code.py"
_spec = importlib.util.spec_from_file_location("check_moved_code", _SCRIPT)
moved = importlib.util.module_from_spec(_spec)
sys.modules["check_moved_code"] = moved
_spec.loader.exec_module(moved)

BEFORE = '''\
"""Before."""
import os

# Shared limit.
LIMIT = 3


def keep(x):
    return x


@decorate
def move(x):
    """Move me."""
    # Why one is added.
    return x + 1  # inline


class Thing:
    def method(self):
        return os.name
'''

KEPT = '''\
"""Before."""
import os
from new import LIMIT, move


def keep(x):
    return x


class Thing:
    def method(self):
        return os.name
'''

NEW = '''\
"""New."""
# Shared limit.
LIMIT = 3


@decorate
def move(x):
    """Move me."""
    # Why one is added.
    return x + 1  # inline
'''


def _problems(kept=KEPT, new=NEW):
    after = {"old.py": kept, "new.py": new}
    return moved.compare(moved.snapshot({"old.py": BEFORE}), moved.snapshot(after))


def test_a_clean_move_has_no_problems():
    assert _problems() == []


def test_changed_code_is_reported():
    [problem] = _problems(new=NEW.replace("x + 1", "x + 2"))
    assert problem.startswith("changed: move (old.py:13 -> new.py:")


def test_a_changed_decorator_is_reported():
    [problem] = _problems(new=NEW.replace("@decorate\n", ""))
    assert problem.startswith("changed: move")


def test_a_changed_constant_is_reported():
    [problem] = _problems(new=NEW.replace("LIMIT = 3", "LIMIT = 4"))
    assert problem.startswith("changed: LIMIT")


@pytest.mark.parametrize("comment", ["    # Why one is added.\n", "  # inline"])
def test_a_comment_missing_from_a_function_is_reported(comment):
    [problem] = _problems(new=NEW.replace(comment, ""))
    assert problem == f"comment missing from move (old.py:13): {comment.strip()}"


def test_a_comment_missing_between_functions_is_reported():
    [problem] = _problems(new=NEW.replace("# Shared limit.\n", ""))
    assert problem == "comment missing (old.py:4): # Shared limit."


def test_a_missing_function_is_reported():
    problems = _problems(new=NEW.split("@decorate")[0])
    assert problems == ["disappeared: move (old.py:13)"]


def test_a_copy_left_behind_is_reported():
    problems = _problems(kept=KEPT + "\n\nLIMIT = 3\n")
    assert len(problems) == 1
    assert problems[0].startswith("defined more than once: LIMIT")


def test_a_logger_in_each_module_is_expected():
    log = "log = logging.getLogger(__name__)\n"
    before = moved.snapshot({"old.py": log})
    assert moved.compare(before, moved.snapshot({"old.py": log, "new.py": log})) == []


def test_a_method_moved_to_another_class_is_matched_by_its_last_name():
    before = moved.snapshot({"a.py": "class A:\n    def f(self):\n        return 1\n"})
    after = moved.snapshot({"b.py": "class B:\n    def f(self):\n        return 1\n"})
    assert moved.compare(before, after) == []


def _commit(repo, files, message):
    for name, text in files.items():
        (repo / name).parent.mkdir(exist_ok=True)
        (repo / name).write_text(text)
    who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "-C", str(repo), "add", *files], check=True)
    subprocess.run(
        ["git", "-C", str(repo), *who, "commit", "-q", "--no-verify", "-m", message],
        check=True,
    )


def test_the_command_compares_two_revisions(tmp_path, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    _commit(
        tmp_path, {"old.py": BEFORE, "tests/test_a.py": "def t():\n    pass\n"}, "a"
    )
    _commit(
        tmp_path, {"old.py": KEPT, "new.py": NEW, "tests/test_a.py": "x = 1\n"}, "b"
    )
    repo = ["--repo", str(tmp_path)]
    assert moved.main(["HEAD~1", "HEAD", *repo]) == 0
    assert moved.main(["HEAD", "HEAD", *repo]) == 0

    _commit(tmp_path, {"new.py": NEW.replace("  # inline", "")}, "c")
    assert moved.main(["HEAD~2", *repo]) == 1
    assert "comment missing from move" in capsys.readouterr().out
