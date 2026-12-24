"""Authored Observable cell helpers."""

from __future__ import annotations

import dataclasses
import textwrap
from typing import Any, NotRequired, TypedDict, cast

from ._cell_ids import _MAX_SAFE_CELL_ID, _is_safe_cell_id
from ._serialize import SCRIPT_TYPES, Mode
from .types import CellFormat


class NotebookCellSpec(TypedDict):
    id: int
    value: str
    mode: Mode
    key: NotRequired[str]
    pinned: NotRequired[bool]
    hidden: NotRequired[bool]
    output: NotRequired[str]
    format: NotRequired[str]
    database: NotRequired[str]
    since: NotRequired[str | float]


@dataclasses.dataclass(frozen=True)
class Cell:
    """Notebook Kit cell authored from Python source.

    Source strings are dedented and stripped of leading or trailing newlines
    unless ``raw=True``. ``database`` and ``since`` configure SQL cells.
    ``format`` names the representation that a data loader cell writes.
    """

    source: str
    mode: Mode = "ojs"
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
        if self.mode not in SCRIPT_TYPES:
            raise ValueError(f"Unsupported Observable cell mode: {self.mode!r}")
        if self.key is not None and (not isinstance(self.key, str) or not self.key):
            raise ValueError("cell key must be a non-empty string or None")
        if self.id is not None and (
            not isinstance(self.id, int) or isinstance(self.id, bool)
        ):
            raise TypeError("cell id must be an integer or None")
        if self.id is not None and not _is_safe_cell_id(self.id):
            raise ValueError(f"cell id must be between 1 and {_MAX_SAFE_CELL_ID}")
        if self.raw:
            return
        source = textwrap.dedent(self.source).strip("\n")
        object.__setattr__(self, "source", source)

    def _to_spec(self, generated_id: int) -> NotebookCellSpec:
        spec: dict[str, Any] = {
            "id": self.id if self.id is not None else generated_id,
            "value": self.source,
            "mode": self.mode,
        }
        if not self.display:
            spec["hidden"] = True
        if self.pinned:
            spec["pinned"] = True
        for name in ("key", "output", "database", "format", "since"):
            value = getattr(self, name)
            if value is not None:
                spec[name] = value
        return cast(NotebookCellSpec, spec)


NotebookCellInput = Cell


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


def coerce_cell(source: NotebookCellInput) -> Cell:
    if isinstance(source, Cell):
        return source
    raise TypeError("notebook cells must be created with obs.Cell or a cell helper")
