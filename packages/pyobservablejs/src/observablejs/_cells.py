"""Authored Observable cell helpers."""

from __future__ import annotations

import dataclasses
import textwrap
from typing import Any, Literal, TypeAlias, get_args

CellMode: TypeAlias = Literal[
    "js",
    "ts",
    "tsx",
    "ojs",
    "md",
    "html",
    "tex",
    "dot",
    "sql",
    "sql.view",
    "node",
    "python",
    "r",
]
CellFormat: TypeAlias = Literal[
    "text",
    "blob",
    "buffer",
    "json",
    "csv",
    "tsv",
    "jpeg",
    "gif",
    "webp",
    "png",
    "arrow",
    "parquet",
    "html",
    "svg",
    "xml",
]

_MODES = frozenset(get_args(CellMode))
_MAX_SAFE_ID = (1 << 53) - 1


@dataclasses.dataclass(frozen=True)
class Cell:
    """Notebook Kit cell authored from Python source.

    Source strings are dedented and stripped of leading or trailing newlines
    unless ``raw=True``. ``database`` and ``since`` configure SQL cells.
    ``format`` names the representation that a data loader cell writes.
    """

    source: str
    mode: CellMode = "ojs"
    key: str | None = None
    display: bool = True
    raw: bool = False
    id: int | None = None
    pinned: bool = False
    output: str | None = None
    database: str | None = None
    format: CellFormat | None = None
    since: str | float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source, str):
            raise TypeError("cell source must be a string")
        if self.mode not in _MODES:
            raise ValueError(f"Unsupported Observable cell mode: {self.mode!r}")
        if self.key is not None and (not isinstance(self.key, str) or not self.key):
            raise ValueError("cell key must be a non-empty string or None")
        if self.id is not None and type(self.id) is not int:
            raise TypeError("cell id must be an integer or None")
        if self.id is not None and not 1 <= self.id <= _MAX_SAFE_ID:
            raise ValueError(f"cell id must be between 1 and {_MAX_SAFE_ID}")
        if self.raw:
            return
        source = textwrap.dedent(self.source).strip("\n")
        object.__setattr__(self, "source", source)

    def _to_spec(self) -> dict[str, Any]:
        """Return the cell for the TypeScript library.

        Notebook Kit pins code cells that say nothing about it, so ``pinned`` is
        always explicit.
        """

        spec = {
            "id": self.id,
            "value": self.source,
            "mode": self.mode,
            "pinned": self.pinned,
            "hidden": not self.display,
        }
        for name in ("key", "output", "database", "format", "since"):
            if (value := getattr(self, name)) is not None:
                spec[name] = value
        return spec


def ojs(
    source: str,
    *,
    key: str | None = None,
    display: bool = True,
    raw: bool = False,
    id: int | None = None,
    pinned: bool = False,
    output: str | None = None,
) -> Cell:
    """Return an Observable JavaScript source cell."""

    return Cell(
        source,
        mode="ojs",
        key=key,
        display=display,
        raw=raw,
        id=id,
        pinned=pinned,
        output=output,
    )


def js(
    source: str,
    *,
    key: str | None = None,
    display: bool = True,
    raw: bool = False,
    id: int | None = None,
    pinned: bool = False,
    output: str | None = None,
) -> Cell:
    """Return a standard JavaScript module source cell."""

    return Cell(
        source,
        mode="js",
        key=key,
        display=display,
        raw=raw,
        id=id,
        pinned=pinned,
        output=output,
    )


def tsx(
    source: str,
    *,
    key: str | None = None,
    display: bool = True,
    raw: bool = False,
    id: int | None = None,
    pinned: bool = False,
    output: str | None = None,
) -> Cell:
    """Return a TypeScript source cell that can contain React JSX."""

    return Cell(
        source,
        mode="tsx",
        key=key,
        display=display,
        raw=raw,
        id=id,
        pinned=pinned,
        output=output,
    )


def md(
    source: str,
    *,
    key: str | None = None,
    display: bool = True,
    raw: bool = False,
    id: int | None = None,
    pinned: bool = False,
    output: str | None = None,
) -> Cell:
    """Return a Markdown source cell."""

    return Cell(
        source,
        mode="md",
        key=key,
        display=display,
        raw=raw,
        id=id,
        pinned=pinned,
        output=output,
    )


def html(
    source: str,
    *,
    key: str | None = None,
    display: bool = True,
    raw: bool = False,
    id: int | None = None,
    pinned: bool = False,
    output: str | None = None,
) -> Cell:
    """Return an HTML source cell."""

    return Cell(
        source,
        mode="html",
        key=key,
        display=display,
        raw=raw,
        id=id,
        pinned=pinned,
        output=output,
    )


def sql(
    source: str,
    *,
    key: str | None = None,
    display: bool = True,
    raw: bool = False,
    id: int | None = None,
    pinned: bool = False,
    output: str | None = None,
    database: str = "var:db",
    since: str | float | None = None,
) -> Cell:
    """Return a SQL source cell.

    ``output`` names the query result for other cells. ``database`` selects a
    JavaScript variable with ``var:<name>``, or a SQLite or DuckDB attachment
    with ``file:<name>``. Other names read results that Notebook Kit cached,
    no older than ``since``.
    """

    return Cell(
        source,
        mode="sql",
        key=key,
        display=display,
        raw=raw,
        id=id,
        pinned=pinned,
        output=output,
        database=database,
        since=since,
    )
