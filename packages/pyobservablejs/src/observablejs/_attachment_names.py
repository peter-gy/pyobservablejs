"""Attachment identity shared by registration, discovery, and lookup."""

from __future__ import annotations

import re


def attachment_name(name: str) -> str:
    """Return the identity of an attachment, matching the browser runtime.

    A path is relative to the notebook, so ``./data/../rows.csv`` and ``rows.csv``
    name one file. URLs identify themselves.
    """
    if is_url(name):
        return name
    root = "/" if name.startswith("/") else ""
    parts: list[str] = []
    for part in name.split("/"):
        if part in {"", "."}:
            continue
        if part != "..":
            parts.append(part)
        elif parts and parts[-1] != "..":
            parts.pop()
        elif not root:
            parts.append(part)
    return root + "/".join(parts)


def is_url(value: str) -> bool:
    # A drive letter satisfies URI scheme grammar but names a local Windows path.
    if re.match(r"^[a-zA-Z]:", value):
        return False
    return bool(re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", value))
