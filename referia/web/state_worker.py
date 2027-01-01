"""A process that works out a study's state, so that the server stays free (CIP-0045).

Working it out takes seconds and uses the processor throughout, so in the
server it would hold up every other request. The process is started when first
needed and then kept, with what it has read. It ends with the server: when the
server's end of the pipe closes, there is nothing more to read.
"""

from __future__ import annotations

import multiprocessing
import signal
import threading
import traceback
from typing import Any

__all__ = ["StateError", "StateWorker"]


class StateError(RuntimeError):
    """The state could not be worked out. The message is for the person using the page."""


def _serve(connection: Any) -> None:
    """Answer each study root received with ``(state, error)`` until the pipe closes."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl-C is for the server, which closes the pipe
    import yaml

    from referia.assess.pipeline_state import FileCache, pipeline_state
    from referia.assess.variants import VariantError

    caches: dict[str, FileCache] = {}
    while True:
        try:
            root = connection.recv()
        except EOFError:
            return
        try:
            answer = pipeline_state(root, cache=caches.setdefault(root, FileCache())), None
        except (VariantError, OSError, yaml.YAMLError) as exc:
            answer = None, str(exc)
        except Exception:  # the process must outlive a fault in one study
            traceback.print_exc()
            answer = None, "something went wrong; the server log has the details"
        connection.send(answer)


class StateWorker:
    """Runs :func:`~referia.assess.pipeline_state.pipeline_state` in its own process."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._process: Any = None
        self._connection: Any = None

    def state(self, root: str) -> dict[str, Any]:
        """The state of the study at *root*. Blocks, so call it from a thread.

        Raises :class:`StateError` if it cannot be worked out. A process that
        has died is replaced the next time.
        """
        with self._lock:
            if self._process is None or not self._process.is_alive():
                self._start()
            try:
                self._connection.send(root)
                state, error = self._connection.recv()
            except (EOFError, OSError) as exc:
                self._stop()
                raise StateError("the process that checks the results ended; try again") from exc
        if error is not None:
            raise StateError(error)
        return state

    def close(self) -> None:
        """End the process, if there is one."""
        with self._lock:
            self._stop()

    def _start(self) -> None:
        self._stop()
        # Not forked: the server has threads, and a fork could copy a held lock.
        context = multiprocessing.get_context("spawn")
        self._connection, theirs = context.Pipe()
        self._process = context.Process(
            target=_serve, args=(theirs,), name="referia-pipeline-state", daemon=True
        )
        self._process.start()
        theirs.close()

    def _stop(self) -> None:
        if self._connection is not None:
            self._connection.close()
        if self._process is not None:
            # Ending takes about half a second, and longer on a busy machine.
            self._process.join(timeout=10)
            if self._process.is_alive():
                self._process.terminate()
                self._process.join(timeout=5)
        self._connection = self._process = None
