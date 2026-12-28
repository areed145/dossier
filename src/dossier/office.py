"""Office files are zips of XML. What every reader of one needs: to know one, and to refuse what can't be opened."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Sequence

from .readers import CannotRead

MOST_UNPACKED = 500_000_000  # bytes; a small zip can hold a great deal
OLD = b"\xd0\xcf\x11\xe0"  # Office before 2007, and any Office file with a password


def opened(content: bytes) -> bool:
    """Whether it is a zip that can be opened. An Office file that can't says why."""
    if content.startswith(OLD):
        raise CannotRead("it is an Office file from before 2007, or has a password: save it as .xlsx or .docx without one")
    if not content.startswith(b"PK"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            size = sum(i.file_size for i in z.infolist())
    except zipfile.BadZipFile as e:
        raise CannotRead("the file is damaged") from e
    if size > MOST_UNPACKED:
        raise CannotRead(f"it unpacks to more than {MOST_UNPACKED:,} bytes")
    return True


def some(of: Sequence[object]) -> str:
    return ", ".join(map(str, of[:10])) + (f" and {len(of) - 10} more" if len(of) > 10 else "")
