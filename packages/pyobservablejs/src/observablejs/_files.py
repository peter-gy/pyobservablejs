"""Files that Python provides to a notebook as attachments."""

from __future__ import annotations

import base64
import mimetypes
import pathlib
import posixpath
import re
from collections.abc import Container, Iterable, Mapping
from typing import TYPE_CHECKING, cast

if TYPE_CHECKING:
    from .types import FileInput, FileSpec

_MIME_TYPES = {
    ".arrow": "application/vnd.apache.arrow.file",
    ".db": "application/vnd.sqlite3",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".parquet": "application/vnd.apache.parquet",
    ".sqlite": "application/vnd.sqlite3",
    ".sqlite3": "application/vnd.sqlite3",
}


def attachment_name(name: str) -> str:
    """Return the identity of an attachment, as the runtime computes it.

    A path is relative to the notebook, so ``./data/../rows.csv`` and ``rows.csv``
    name one file. URLs identify themselves.
    """

    return name if is_url(name) else posixpath.normpath(name)


def is_url(value: str) -> bool:
    # One letter before the colon is a Windows drive.
    return bool(re.match(r"[a-zA-Z][a-zA-Z0-9+.-]+:", value))


def normalize_files(
    files: Mapping[str, FileInput] | None, base_path: str | pathlib.Path | None
) -> dict[str, FileSpec]:
    """Return attachment records for the URLs, paths, and records that a caller names."""

    if files is None:
        return {}
    if not isinstance(files, Mapping):
        raise TypeError("files must map attachment names to URLs, paths, or records")
    base = pathlib.Path(base_path or ".").expanduser()
    attachments: dict[str, FileSpec] = {}
    for key, value in files.items():
        name = attachment_name(key)
        if name in attachments:
            raise ValueError(f"files name the attachment {name!r} more than once")
        if isinstance(value, Mapping):
            attachments[name] = _record(name, value)
        elif isinstance(value, str) and is_url(value):
            attachments[name] = {"url": value, "mimeType": _mime_type(name)}
        else:
            attachments[name] = _embed(name, base / pathlib.Path(value).expanduser())
    return attachments


def local_files(
    names: Iterable[str], base_path: str | pathlib.Path, known: Container[str]
) -> dict[str, FileSpec]:
    """Return records for the names that are files under ``base_path``."""

    base = pathlib.Path(base_path).expanduser()
    return {
        name: _embed(name, base / name)
        for name in names
        if name not in known and (base / name).is_file()
    }


def _record(name: str, value: Mapping[str, object]) -> FileSpec:
    if not isinstance(value.get("url"), str):
        raise TypeError(f"file record for {name!r} must contain a string 'url'")
    fields = ("url", "mimeType", "lastModified", "size")
    return cast(
        "FileSpec",
        {
            "mimeType": _mime_type(name),
            **{field: value[field] for field in fields if field in value},
        },
    )


def _embed(name: str, path: pathlib.Path) -> FileSpec:
    data = path.read_bytes()
    mime_type = _mime_type(name)
    encoded = base64.b64encode(data).decode("ascii")
    return {
        "url": f"data:{mime_type};base64,{encoded}",
        "mimeType": mime_type,
        "size": len(data),
    }


def _mime_type(name: str) -> str:
    suffix = posixpath.splitext(name)[1].lower()
    return (
        _MIME_TYPES.get(suffix)
        or mimetypes.guess_type(name)[0]
        or "application/octet-stream"
    )
