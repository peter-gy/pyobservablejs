"""Static facts about a notebook definition, produced by the TypeScript analyzer."""

from __future__ import annotations

import dataclasses
from typing import TYPE_CHECKING, Literal

from ._graph import DependencyEdge, NotebookGraph
from ._wire import (
    optional_string,
    wire_integer,
    wire_object,
    wire_sequence,
    wire_string,
    wire_strings,
)

if TYPE_CHECKING:
    from ._notebook import Notebook
    from ._notebook_cells import NotebookCell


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
    mode: str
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
class NotebookAnalysis:
    cells: tuple[CellAnalysis, ...]
    graph: NotebookGraph

    def defining_cells(self, name: str) -> tuple[NotebookCell, ...]:
        return tuple(cell for cell in self.graph.cells if name in cell.defines)


_CELL_FIELDS = {
    "id",
    "index",
    "key",
    "mode",
    "defines",
    "references",
    "output",
    "outputs",
    "runtimeOutputs",
    "autodisplay",
    "autoview",
    "automutable",
    "source",
    "pinned",
    "hidden",
    "files",
    "urls",
    "databases",
    "secrets",
}


def decode_analysis(value: object, notebook: Notebook) -> NotebookAnalysis:
    raw = wire_object(
        value,
        {
            "title",
            "theme",
            "runtimeProfile",
            "cells",
            "graph",
            "attachments",
            "imports",
        },
    )
    count = len(notebook.cells)
    imports: list[list[ImportInfo]] = [[] for _ in range(count)]
    for item in wire_sequence(raw["imports"]):
        index, imported = _import(item)
        if index >= count:
            raise ValueError("Notebook response references an unknown cell")
        imports[index].append(imported)
    cells: list[CellAnalysis] = []
    indexes: dict[int, int] = {}
    for position, item in enumerate(wire_sequence(raw["cells"])):
        cell = wire_object(item, _CELL_FIELDS, {"error"})
        if wire_integer(cell["index"]) != position or position >= count:
            raise ValueError("Notebook response cells do not match the definition")
        indexes[wire_integer(cell["id"])] = position
        defines = wire_strings(cell["defines"])
        cells.append(
            CellAnalysis(
                mode=wire_string(cell["mode"]),
                defines=defines,
                references=wire_strings(cell["references"]),
                runtime_names=frozenset(
                    (*defines, *wire_strings(cell["runtimeOutputs"]))
                ),
                files=wire_strings(cell["files"]),
                urls=wire_strings(cell["urls"]),
                databases=wire_strings(cell["databases"]),
                secrets=wire_strings(cell["secrets"]),
                imports=tuple(imports[position]),
                error=optional_string(cell.get("error")),
            )
        )
    if len(cells) != count or len(indexes) != count:
        raise ValueError("Notebook response cells do not match the definition")
    edges: list[DependencyEdge] = []
    for item in wire_sequence(wire_object(raw["graph"], {"cells", "edges"})["edges"]):
        edge = wire_object(item, {"from", "to", "variable"})
        source, target = indexes.get(edge["from"]), indexes.get(edge["to"])
        if source is None or target is None:
            raise ValueError("Notebook response references an unknown cell")
        edges.append(
            DependencyEdge(
                notebook.cells[source],
                notebook.cells[target],
                wire_string(edge["variable"]),
            )
        )
    return NotebookAnalysis(
        tuple(cells),
        NotebookGraph(tuple(notebook.cells), tuple(edges)),
    )


def _import(value: object) -> tuple[int, ImportInfo]:
    raw = wire_object(
        value, {"cell", "kind", "source", "resolved", "bindings", "injections"}
    )
    if raw["kind"] not in {"static", "dynamic"}:
        raise ValueError("Notebook response has an invalid import kind")
    return wire_integer(raw["cell"]), ImportInfo(
        raw["kind"],
        optional_string(raw["source"]),
        optional_string(raw["resolved"]),
        _bindings(raw["bindings"]),
        _bindings(raw["injections"]),
    )


def _bindings(value: object) -> tuple[ImportBinding, ...]:
    entries = (
        wire_object(item, {"imported", "local"}) for item in wire_sequence(value)
    )
    return tuple(
        ImportBinding(wire_string(entry["imported"]), wire_string(entry["local"]))
        for entry in entries
    )
