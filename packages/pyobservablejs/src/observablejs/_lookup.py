"""Errors for names that a notebook does not define."""

from __future__ import annotations

import difflib
from collections.abc import Iterable


def unknown_name(
    kind: str, name: object, known: Iterable[str], *, note: str = ""
) -> KeyError:
    """Return a ``KeyError`` that suggests the closest known name."""

    matches = difflib.get_close_matches(str(name), tuple(known), n=1)
    hint = f". Did you mean {matches[0]!r}?" if matches else ""
    return KeyError(f"Unknown {kind}: {name!r}{hint}{note}")
