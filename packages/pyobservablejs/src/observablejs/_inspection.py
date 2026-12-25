"""What the TypeScript library finds in a notebook source, decoded for Python."""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, Literal

from ._cells import Cell
from ._wire import (
    optional_string,
    wire_integer,
    wire_object,
    wire_sequence,
    wire_string,
    wire_strings,
)

if TYPE_CHECKING:
    from .types import FileSpec


@dataclasses.dataclass(frozen=True)
class ImportBinding:
    """An imported symbol and the local name bound to it."""

    imported: str
    local: str


@dataclasses.dataclass(frozen=True)
class ImportInfo:
    """An import that a cell declares.

    ``source`` is the specifier in the cell. ``resolved`` is the URL that loads.
    Both are ``None`` for a dynamic import with a computed specifier.
    """

    kind: Literal["static", "dynamic"]
    source: str | None
    resolved: str | None
    bindings: tuple[ImportBinding, ...]
    injections: tuple[ImportBinding, ...]


@dataclasses.dataclass(frozen=True)
class CellAnalysis:
    """What static analysis finds in one cell."""

    defines: tuple[str, ...]
    references: tuple[str, ...]
    runtime_names: frozenset[str]
    files: tuple[str, ...]
    urls: tuple[str, ...]
    databases: tuple[str, ...]
    secrets: tuple[str, ...]
    imports: tuple[ImportInfo, ...]
    error: str | None


@dataclasses.dataclass(frozen=True)
class NotebookInspection:
    """One notebook source with its cells, their analysis, and their dependencies."""

    title: str
    theme: Any
    runtime_profile: Literal["notebook-kit", "observable"]
    cells: tuple[Cell, ...]
    analysis: tuple[CellAnalysis, ...]
    # Positions of the defining and the reading cell, and the name between them.
    edges: tuple[tuple[int, int, str], ...]
    attachments: Mapping[str, FileSpec]
    modules: tuple[str, ...]
    missing: tuple[str, ...]


def decode_inspection(value: object) -> NotebookInspection:
    """Decode the ``NotebookInspection`` record of the runtime package."""

    raw = wire_object(
        value,
        {
            "title",
            "theme",
            "runtimeProfile",
            "cells",
            "edges",
            "attachments",
            "modules",
            "missing",
        },
    )
    records = [wire_object(item, _CELL_FIELDS) for item in wire_sequence(raw["cells"])]
    positions = {record["id"]: index for index, record in enumerate(records)}
    return NotebookInspection(
        title=wire_string(raw["title"]),
        theme=raw["theme"],
        runtime_profile=raw["runtimeProfile"],
        cells=tuple(map(_cell, records)),
        analysis=tuple(map(_analysis, records)),
        edges=tuple(
            (
                positions[edge["from"]],
                positions[edge["to"]],
                wire_string(edge["variable"]),
            )
            for edge in (
                wire_object(item, {"from", "to", "variable"})
                for item in wire_sequence(raw["edges"])
            )
        ),
        attachments=raw["attachments"],
        modules=wire_strings(raw["modules"]),
        missing=wire_strings(raw["missing"]),
    )


_CELL_FIELDS = {
    "index",
    "id",
    "key",
    "mode",
    "source",
    "pinned",
    "hidden",
    "output",
    "database",
    "format",
    "since",
    "defines",
    "references",
    "runtimeOutputs",
    "files",
    "urls",
    "databases",
    "secrets",
    "imports",
    "error",
}


def _cell(raw: Mapping[str, Any]) -> Cell:
    return Cell(
        raw["source"],
        mode=raw["mode"],
        key=raw["key"] or None,
        display=not raw["hidden"],
        raw=True,
        id=wire_integer(raw["id"]),
        pinned=raw["pinned"],
        output=raw["output"],
        database=raw["database"],
        format=raw["format"],
        since=raw["since"],
    )


def _analysis(raw: Mapping[str, Any]) -> CellAnalysis:
    defines = wire_strings(raw["defines"])
    return CellAnalysis(
        defines=defines,
        references=wire_strings(raw["references"]),
        runtime_names=frozenset((*defines, *wire_strings(raw["runtimeOutputs"]))),
        files=wire_strings(raw["files"]),
        urls=wire_strings(raw["urls"]),
        databases=wire_strings(raw["databases"]),
        secrets=wire_strings(raw["secrets"]),
        imports=tuple(map(_import, wire_sequence(raw["imports"]))),
        error=optional_string(raw["error"]),
    )


def _import(value: object) -> ImportInfo:
    raw = wire_object(value, {"kind", "source", "resolved", "bindings", "injections"})
    return ImportInfo(
        raw["kind"],
        optional_string(raw["source"]),
        optional_string(raw["resolved"]),
        _bindings(raw["bindings"]),
        _bindings(raw["injections"]),
    )


def _bindings(value: object) -> tuple[ImportBinding, ...]:
    return tuple(ImportBinding(**item) for item in wire_sequence(value))
