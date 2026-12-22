from pathlib import Path

import filetype


def detect_mime(path: Path) -> str | None:
    """Detect the content type from magic bytes; None when unknown."""
    return filetype.guess_mime(str(path))


def is_external(uri: str) -> bool:
    return uri.startswith(("http://", "https://"))
