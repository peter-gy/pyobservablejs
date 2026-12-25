"""The definition of a notebook: its source, cells, files, and supplied imports."""

from __future__ import annotations

import dataclasses
import itertools
import json
import pathlib
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from ._cells import Cell
from ._files import local_files, normalize_files
from ._inspection import NotebookInspection
from ._library import NotebookSource, inspect_source
from ._themes import normalize_theme
from .types import FileInput, FileSpec, Theme


@dataclasses.dataclass(eq=False)
class NotebookModel:
    """A notebook source with the cells and files that Python reads from it.

    ``source`` goes to every engine and view as it is. ``files`` holds the files
    that Python provides, and ``attachments`` adds those of the source.
    """

    source: NotebookSource
    title: str
    theme: Theme | None
    cells: tuple[Cell, ...]
    files: Mapping[str, FileSpec]
    attachments: Mapping[str, FileSpec]
    runtime_profile: Literal["notebook-kit", "observable"] = "notebook-kit"
    imports: Mapping[str, NotebookModel] = dataclasses.field(default_factory=dict)
    _inspection: NotebookInspection | None = None

    @property
    def authored(self) -> bool:
        """Whether Python wrote the cells, so the theme is Python's to change."""

        return isinstance(self.source, Mapping) and "cells" in self.source

    @property
    def inspection(self) -> NotebookInspection:
        """The static analysis of the source, which authored cells get on first use."""

        if self._inspection is None:
            self._inspection, _ = _inspect(self.source, self.files)
        return self._inspection


def authored_model(
    cells: Sequence[Cell],
    *,
    title: str,
    theme: Theme | None,
    files: Mapping[str, FileInput] | None,
    imports: Mapping[str, NotebookModel],
    base_path: str | pathlib.Path | None,
) -> NotebookModel:
    """Return the model of cells written in Python."""

    numbered = _number(cells)
    attachments = normalize_files(files, base_path)
    return NotebookModel(
        source={"title": title, "cells": [cell._to_spec() for cell in numbered]},
        title=title,
        theme=normalize_theme(theme),
        cells=numbered,
        files=attachments,
        attachments=attachments,
        imports=imports,
    )


def source_model(
    source: NotebookSource,
    *,
    files: Mapping[str, FileInput] | None,
    imports: Mapping[str, NotebookModel],
    base_path: str | pathlib.Path | None = None,
) -> NotebookModel:
    """Return the model of Notebook Kit HTML or an ObservableHQ document.

    With a ``base_path``, the files and modules that the cells use and that exist
    there become attachments.
    """

    inspection, provided = _inspect(
        source, normalize_files(files, base_path), base_path
    )
    return NotebookModel(
        source=source,
        title=inspection.title,
        theme=inspection.theme,
        cells=inspection.cells,
        files=provided,
        attachments={**inspection.attachments, **provided},
        runtime_profile=inspection.runtime_profile,
        imports=imports,
        _inspection=inspection,
    )


def document_source(document: Mapping[str, Any]) -> NotebookSource:
    """Return an ObservableHQ document as a source, detached from the caller's objects."""

    if not isinstance(document, Mapping):
        raise TypeError("ObservableHQ document must be a mapping")
    return {"document": json.loads(json.dumps(document, default=dict))}


def _inspect(
    source: NotebookSource,
    files: Mapping[str, FileSpec],
    base_path: str | pathlib.Path | None = None,
) -> tuple[NotebookInspection, Mapping[str, FileSpec]]:
    """Return the analysis of a source, and its files with those under ``base_path``.

    The analysis needs the code of modules, whose imports can name more of them. Other
    files can be large, so only their names count.
    """

    modules: dict[str, FileSpec] = {}
    while True:
        inspection = inspect_source(source, modules)
        if base_path is not None:
            files = {**files, **local_files(inspection.missing, base_path, files)}
        known = {name: files[name] for name in inspection.modules if name in files}
        if known.keys() == modules.keys():
            return inspection, files
        modules = known


def _number(cells: Sequence[Cell]) -> tuple[Cell, ...]:
    """Give each cell without an id the next free one, and check its identity."""

    if not all(isinstance(cell, Cell) for cell in cells):
        raise TypeError("notebook cells must be created with obs.Cell or a cell helper")
    _require_unique("ids", [cell.id for cell in cells if cell.id is not None])
    _require_unique("keys", [cell.key for cell in cells if cell.key is not None])
    declared = {cell.id for cell in cells}
    free = (id for id in itertools.count(1) if id not in declared)
    return tuple(
        dataclasses.replace(cell, id=next(free), raw=True) if cell.id is None else cell
        for cell in cells
    )


def _require_unique(name: str, values: Sequence[int | str]) -> None:
    repeated = [value for value, count in Counter(values).items() if count > 1]
    if repeated:
        listed = ", ".join(map(repr, repeated))
        raise ValueError(f"Notebook cell {name} must be unique: {listed}")
