"""Who is using referia on this machine (CIP-0038, local identity).

The name is recorded, not checked: it says who a run was for, and grants
nothing.
"""

from __future__ import annotations

import getpass
import os

ACTOR_ENV = "REFERIA_ACTOR"


def local_identity() -> str | None:
    """The name set in ``REFERIA_ACTOR``, else the operating system user.

    Returns ``None`` when neither is known, for example in a container whose
    user id has no account.
    """
    configured = " ".join(os.environ.get(ACTOR_ENV, "").split())
    if configured:
        return configured
    try:
        return getpass.getuser() or None
    except (ImportError, KeyError, OSError):
        return None
