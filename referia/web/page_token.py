"""Check that a request to start or stop a run came from one of our own pages (CIP-0045).

Any page open in the same browser can send a request to a local server. It
cannot read our pages, though, so it cannot know the token they hold. A new
token is made each time the server starts.
"""

from __future__ import annotations

import secrets
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

__all__ = ["TOKEN_HEADER", "require_page_token"]

TOKEN_HEADER = "X-Referia-Token"
_REFUSED = "This page is out of date or is not from this server. Reload it and try again."


def require_page_token(request: Request) -> None:
    """Refuse (403) a request without the token, or sent from another site's page."""
    origin = request.headers.get("origin")
    # A proxy may replace Host. Another site's page can set neither header.
    hosts = {request.headers.get("host"), request.headers.get("x-forwarded-host")}
    if origin is not None and urlsplit(origin).netloc not in hosts - {None, ""}:
        raise HTTPException(status_code=403, detail=_REFUSED)
    sent = request.headers.get(TOKEN_HEADER, "")
    if not secrets.compare_digest(sent.encode(), request.app.state.page_token.encode()):
        raise HTTPException(status_code=403, detail=_REFUSED)
