"""Keep what was worked out from files until one of them changes (CIP-0045)."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Hashable, Iterable

__all__ = ["FileCache"]

# A file changed more recently than this could change again and keep its time.
_SETTLED_NS = 2_000_000_000


class FileCache:
    """Values worked out from files, kept in memory until a file changes.

    A file counts as unchanged while its size, modification time and inode are
    the same. Links are followed, so linked files are read once. Not for use
    by several threads at once.
    """

    def __init__(self) -> None:
        self._kept: dict[Hashable, tuple[Any, dict[Path, tuple[int, int, int] | None]]] = {}

    def get(self, path: Path, read: Callable[[Path], Any]) -> Any:
        """``read(path)``, or what it gave last time if the file is the same."""
        real = path.resolve()
        kept = self.recall((read, real))
        if kept is None:
            started = time.time_ns()
            kept = read(path)
            self.remember((read, real), kept, [real], started)
        return kept

    def recall(self, key: Hashable) -> Any:
        """The value remembered for *key*, or ``None`` if a file it came from has changed."""
        value, stamps = self._kept.get(key, (None, {}))
        if all(_stamp(path) == stamp for path, stamp in stamps.items()):
            return value
        del self._kept[key]
        return None

    def remember(self, key: Hashable, value: Any, files: Iterable[Path], started: int) -> None:
        """Keep *value*, worked out from *files* since *started* (``time.time_ns()``).

        Nothing is kept if a file changed so recently that a further change
        might not show.
        """
        stamps = {path: _stamp(path) for path in files}
        if all(stamp and started - stamp[1] > _SETTLED_NS for stamp in stamps.values()):
            self._kept[key] = (value, stamps)


def _stamp(path: Path) -> tuple[int, int, int] | None:
    try:
        stat = path.stat()
    except OSError:
        return None
    return stat.st_size, stat.st_mtime_ns, stat.st_ino
