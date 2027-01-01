"""How each type of document is shown on a web page (CIP-0047).

The type comes from the file's extension, using the table here.  Python's
``mimetypes`` is not used because it also reads the computer's own list, so its
answer can differ between machines.
"""

from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

PDF_MEDIA_TYPE = "application/pdf"

#: Readers accept the marker anywhere in this many bytes at the start.
_PDF_MARKER_RANGE = 1024


class FileType(NamedTuple):
    """The content type of a file, and whether the browser can show it."""

    media_type: str
    #: True to show the file in the document panel, False to download it.
    in_panel: bool


_OFFICE = "application/vnd.openxmlformats-officedocument"
_HTML = FileType("text/html", True)
_JPEG = FileType("image/jpeg", True)
# Browsers download text/markdown and text/csv, but show text/plain.
_TEXT = FileType("text/plain", True)

FILE_TYPES: dict[str, FileType] = {
    ".pdf": FileType(PDF_MEDIA_TYPE, True),
    ".png": FileType("image/png", True),
    ".jpg": _JPEG,
    ".jpeg": _JPEG,
    ".gif": FileType("image/gif", True),
    ".webp": FileType("image/webp", True),
    ".html": _HTML,
    ".htm": _HTML,
    ".xhtml": FileType("application/xhtml+xml", True),
    ".svg": FileType("image/svg+xml", True),
    ".txt": _TEXT,
    ".md": _TEXT,
    ".markdown": _TEXT,
    ".csv": _TEXT,
    # Chrome does not load a video in a sandboxed document, so offer a download.
    ".mp4": FileType("video/mp4", False),
    ".docx": FileType(f"{_OFFICE}.wordprocessingml.document", False),
    ".xlsx": FileType(f"{_OFFICE}.spreadsheetml.sheet", False),
    ".pptx": FileType(f"{_OFFICE}.presentationml.presentation", False),
    ".ipynb": FileType("application/x-ipynb+json", False),
}

#: A type that is not in the table is a download, until somebody decides how it
#: should be shown.
UNKNOWN_TYPE = FileType("application/octet-stream", False)


def file_type(path: Path | str) -> FileType:
    """Return how to show *path*, going by its extension alone."""
    return FILE_TYPES.get(Path(path).suffix.lower(), UNKNOWN_TYPE)


def is_pdf_name(path: Path | str) -> bool:
    """Return True if the name of *path* says that it is a PDF."""
    return file_type(path).media_type == PDF_MEDIA_TYPE


def has_pdf_marker(path: Path | str) -> bool:
    """Return True if the start of *path* has the ``%PDF-`` marker.

    This reads the file, which makes a cloud folder download it, so call it when
    a document is opened and not when documents are listed.

    :raises OSError: If the file cannot be read.
    """
    with open(path, "rb") as stream:
        return b"%PDF-" in stream.read(_PDF_MARKER_RANGE)
