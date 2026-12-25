"""Anywidget-independent Observable notebook model and input converters."""

from __future__ import annotations

import dataclasses
import pathlib
from collections.abc import Iterable, Mapping, Sequence
from typing import Any, cast

from ._cell_ids import _MAX_SAFE_CELL_ID, _CellIdAllocator, _is_safe_cell_id
from ._cells import (
    Cell,
    NotebookCellInput,
    NotebookCellSpec,
    coerce_cell,
)
from ._files import FileAttachment, embed_local_files, normalize_files
from ._html import parse_html
from ._serialize import SCRIPT_TYPES, Mode, RuntimeProfile, serialize
from ._themes import normalize_theme
from .types import FileInput, Theme


@dataclasses.dataclass(frozen=True)
class NotebookNode:
    """Notebook Kit-compatible cell data without widget state."""

    id: int
    value: str = ""
    mode: Mode = "ojs"
    key: str | None = None
    pinned: bool = False
    hidden: bool = False
    output: str | None = None
    format: str | None = None
    database: str | None = None
    since: str | int | float | None = None
    attrs: Mapping[str, Any] = dataclasses.field(default_factory=dict)

    @classmethod
    def from_cell(cls, cell: Cell, id: int) -> NotebookNode:
        node = cls.from_spec(cell._to_spec(id))
        return dataclasses.replace(node, key=cell.key)

    @classmethod
    def from_spec(cls, spec: Mapping[str, Any]) -> NotebookNode:
        attrs = dict(spec)
        node_id = _int_cell_id(attrs.pop("id"))
        value = "" if (raw_value := attrs.pop("value", "")) is None else str(raw_value)
        mode = _mode(attrs.pop("mode", "ojs"))
        key = _optional_str(attrs.pop("key", None))
        if "name" in attrs:
            raise ValueError("Notebook cell specs use key for public identity")
        return cls(
            id=node_id,
            value=value,
            mode=mode,
            key=key,
            pinned=attrs.pop("pinned", False) is True,
            hidden=attrs.pop("hidden", False) is True,
            output=_optional_str(attrs.pop("output", None)),
            format=_optional_str(attrs.pop("format", None)),
            database=_optional_str(attrs.pop("database", None)),
            since=_since(attrs.pop("since", None)),
            attrs=attrs,
        )

    def to_spec(self) -> NotebookCellSpec:
        spec: dict[str, Any] = {
            "id": self.id,
            "value": self.value,
            "mode": self.mode,
        }
        if self.key is not None:
            spec["key"] = self.key
        if self.pinned:
            spec["pinned"] = True
        if self.hidden:
            spec["hidden"] = True
        for key in ("output", "format", "database", "since"):
            value = getattr(self, key)
            if value is not None:
                spec[key] = value
        for key, value in self.attrs.items():
            if value is not None:
                spec[key] = value
        return cast(NotebookCellSpec, spec)


@dataclasses.dataclass(frozen=True)
class NotebookModel:
    """Prepared notebook data consumed by the widget layer."""

    title: str = "Untitled"
    theme: Theme | None = None
    nodes: tuple[NotebookNode, ...] = ()
    source: str = ""
    attachments: Mapping[str, FileAttachment] = dataclasses.field(default_factory=dict)
    imports: Mapping[str, NotebookModel] = dataclasses.field(default_factory=dict)
    # The ObservableHQ document behind the notebook, as the source records it.
    origin: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    runtime_profile: RuntimeProfile = "notebook-kit"

    @property
    def resolutions(self) -> Mapping[str, str]:
        """Pinned notebook references by the specifier that a cell imports."""

        return self.origin.get("resolutions", {})

    @property
    def lost_modes(self) -> Sequence[str]:
        """Cell languages that the document lost, which analysis restores."""

        return self.origin.get("modes", ())

    def with_modes(self, modes: Sequence[str]) -> NotebookModel:
        """Return the notebook with the cell languages that analysis restored."""

        nodes = tuple(
            dataclasses.replace(node, mode=_mode(mode))
            for node, mode in zip(self.nodes, modes, strict=True)
        )
        origin = {key: value for key, value in self.origin.items() if key != "modes"}
        spec = {
            "title": self.title,
            "theme": self.theme,
            "cells": [node.to_spec() for node in nodes],
        }
        source = serialize(spec, runtime_profile=self.runtime_profile, origin=origin)
        return dataclasses.replace(self, nodes=nodes, origin=origin, source=source)

    @property
    def spec(self) -> dict[str, Any]:
        if self.source:
            return {}
        return {
            "title": self.title,
            "cells": [node.to_spec() for node in self.nodes],
        }

    @property
    def cell_keys(self) -> tuple[str, ...]:
        return tuple(node.key or "" for node in self.nodes)

    def with_imports(self, imports: Mapping[str, NotebookModel]) -> NotebookModel:
        if not imports:
            return self
        return dataclasses.replace(self, imports={**self.imports, **imports})

    def to_html(self) -> str:
        return self.source or serialize({**self.spec, "theme": self.theme})


def notebook_model_from_cells(
    cells: Sequence[NotebookCellInput],
    *,
    title: str,
    theme: Theme | None,
    files: Mapping[str, FileInput] | None,
    base_path: str | pathlib.Path | None,
) -> NotebookModel:
    normalized_theme = normalize_theme(theme)
    nodes = _nodes_from_cells(tuple(coerce_cell(item) for item in cells))
    return NotebookModel(
        title=title,
        theme=normalized_theme,
        nodes=_validate_nodes(nodes),
        attachments=normalize_files(files, base_path=base_path),
    )


def notebook_model_from_html(
    source: str,
    *,
    files: Mapping[str, FileInput] | None,
    base_path: str | pathlib.Path | None,
) -> NotebookModel:
    if not isinstance(source, str):
        raise TypeError("source must be a Notebook Kit HTML string")
    discovered: Mapping[str, FileAttachment] = {}
    if base_path is not None:
        source, discovered = embed_local_files(source, base_path)
    parsed = parse_html(source)
    return NotebookModel(
        title=parsed.title,
        theme=parsed.theme,
        nodes=_validate_nodes(_nodes_from_cells(parsed.cells)),
        source=source,
        attachments={**discovered, **normalize_files(files, base_path=base_path)},
        origin=parsed.origin,
        runtime_profile=parsed.runtime_profile,
    )


def _nodes_from_cells(cells: Sequence[Cell]) -> tuple[NotebookNode, ...]:
    explicit_ids = [cell.id for cell in cells if cell.id is not None]
    duplicates = _duplicates(explicit_ids)
    if duplicates:
        ids = ", ".join(str(cell_id) for cell_id in sorted(duplicates))
        raise ValueError(f"Notebook cell ids must be unique: {ids}")

    allocator = _CellIdAllocator(set(explicit_ids))
    nodes: list[NotebookNode] = []
    for cell in cells:
        if cell.id is None:
            cell_id = allocator.allocate()
        else:
            cell_id = cell.id
            allocator.advance_past(cell_id)
        nodes.append(NotebookNode.from_cell(cell, cell_id))
    return tuple(nodes)


def _validate_nodes(nodes: tuple[NotebookNode, ...]) -> tuple[NotebookNode, ...]:
    invalid_ids = {node.id for node in nodes if not _is_safe_cell_id(node.id)}
    if invalid_ids:
        ids = ", ".join(str(cell_id) for cell_id in sorted(invalid_ids))
        raise ValueError(
            f"Notebook cell ids must be between 1 and {_MAX_SAFE_CELL_ID}: {ids}"
        )
    duplicate_ids = _duplicates(node.id for node in nodes)
    if duplicate_ids:
        ids = ", ".join(str(cell_id) for cell_id in sorted(duplicate_ids))
        raise ValueError(f"Notebook cell ids must be unique: {ids}")
    return _validate_unique_keys(nodes)


def _validate_unique_keys(nodes: tuple[NotebookNode, ...]) -> tuple[NotebookNode, ...]:
    seen: dict[str, int] = {}
    duplicates: set[str] = set()
    for node in nodes:
        if not node.key:
            continue
        if node.key in seen:
            duplicates.add(node.key)
        seen[node.key] = node.id
    if duplicates:
        names = ", ".join(sorted(repr(name) for name in duplicates))
        raise ValueError(f"Observable cell keys must be unique: {names}")
    return nodes


def _duplicates(values: Iterable[int]) -> set[int]:
    seen: set[int] = set()
    duplicates: set[int] = set()
    for value in values:
        if value in seen:
            duplicates.add(value)
        seen.add(value)
    return duplicates


def _int_cell_id(value: object) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise TypeError("Notebook cell id must be an integer")
    if not _is_safe_cell_id(value):
        raise ValueError(f"Notebook cell id must be between 1 and {_MAX_SAFE_CELL_ID}")
    return value


def _mode(value: object) -> Mode:
    if not isinstance(value, str) or value not in SCRIPT_TYPES:
        raise ValueError(f"Unsupported Observable cell mode: {value!r}")
    return cast(Mode, value)


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _since(value: object) -> str | int | float | None:
    if isinstance(value, bool):
        return None
    return value if isinstance(value, str | int | float) else None
