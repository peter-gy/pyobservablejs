"""The static dependency graph between notebook cells."""

from __future__ import annotations

import dataclasses
from collections.abc import Iterable, Mapping
from functools import cached_property
from typing import TYPE_CHECKING

from . import _diagrams

if TYPE_CHECKING:
    from ._notebook_cells import NotebookCell


@dataclasses.dataclass(frozen=True)
class DependencyEdge:
    """``target`` reads ``variable``, which ``source`` defines."""

    source: NotebookCell
    target: NotebookCell
    variable: str


@dataclasses.dataclass(frozen=True)
class NotebookGraph:
    """Cells and the variables that connect them."""

    cells: tuple[NotebookCell, ...]
    edges: tuple[DependencyEdge, ...]

    @property
    def defines(self) -> tuple[str, ...]:
        """Names that the cells define, in notebook order."""

        return _unique(name for cell in self.cells for name in cell.defines)

    @property
    def references(self) -> tuple[str, ...]:
        """Names that the cells read, in notebook order."""

        return _unique(name for cell in self.cells for name in cell.references)

    @property
    def external_references(self) -> tuple[str, ...]:
        """Referenced names that no cell defines: Python variables and builtins."""

        defined = {name for cell in self.cells for name in cell._analysis.runtime_names}
        return tuple(name for name in self.references if name not in defined)

    def to_mermaid(self) -> str:
        """Return a Mermaid flowchart."""

        return _diagrams.mermaid(self)

    def to_d2(self) -> str:
        """Return a D2 diagram."""

        return _diagrams.d2(self)

    def _defining(self, name: str) -> tuple[NotebookCell, ...]:
        return tuple(cell for cell in self.cells if name in cell.defines)

    @cached_property
    def _upstream(self) -> Mapping[int, tuple[int, ...]]:
        return _neighbors((edge.target, edge.source) for edge in self.edges)

    @cached_property
    def _downstream(self) -> Mapping[int, tuple[int, ...]]:
        return _neighbors((edge.source, edge.target) for edge in self.edges)

    def _reachable(
        self, index: int, *, upstream: bool, transitive: bool = True
    ) -> tuple[int, ...]:
        neighbors = self._upstream if upstream else self._downstream
        seen = {index}
        pending = [index]
        while pending:
            for target in neighbors.get(pending.pop(), ()):
                if target not in seen:
                    seen.add(target)
                    if transitive:
                        pending.append(target)
        return tuple(sorted(seen - {index}))

    def _closure(self, indexes: Iterable[int]) -> NotebookGraph:
        """Return the given cells with every cell they depend on."""

        selected = set(indexes)
        for index in tuple(selected):
            selected.update(self._reachable(index, upstream=True))
        return NotebookGraph(
            tuple(cell for cell in self.cells if cell.index in selected),
            tuple(edge for edge in self.edges if edge.target.index in selected),
        )


def _neighbors(
    pairs: Iterable[tuple[NotebookCell, NotebookCell]],
) -> dict[int, tuple[int, ...]]:
    neighbors: dict[int, list[int]] = {}
    for origin, target in pairs:
        neighbors.setdefault(origin.index, []).append(target.index)
    return {index: tuple(targets) for index, targets in neighbors.items()}


def _unique(values: Iterable[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))
