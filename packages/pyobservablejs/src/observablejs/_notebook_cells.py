"""Canonical handles for the cells of one notebook."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TYPE_CHECKING, cast, overload

from ._lookup import unknown_name

if TYPE_CHECKING:
    from ._cells import Cell
    from ._data import DataReference
    from ._inspection import CellAnalysis, ImportInfo
    from ._notebook import Notebook


class NotebookCell:
    """One cell of a notebook, accessed through ``notebook.cells``.

    The definition properties read the notebook model. ``defines`` through
    ``error`` come from static analysis, which parses the notebook without
    evaluating it.
    """

    __slots__ = ("_index", "_owner")
    _owner: Notebook
    _index: int

    def __init__(self) -> None:
        raise TypeError("NotebookCell objects are accessed through notebook.cells")

    @classmethod
    def _create(cls, notebook: Notebook, index: int) -> NotebookCell:
        cell = object.__new__(cls)
        cell._owner = notebook
        cell._index = index
        return cell

    @property
    def index(self) -> int:
        """Zero-based position in the notebook."""

        return self._index

    @property
    def _cell(self) -> Cell:
        return self._owner._model.cells[self._index]

    @property
    def key(self) -> str | None:
        """Public identity, or ``None`` for an anonymous cell."""

        return self._cell.key

    @property
    def id(self) -> int:
        """Notebook Kit serialization identifier."""

        return cast(int, self._cell.id)

    @property
    def mode(self) -> str:
        """Notebook Kit cell mode, such as ``"js"`` or ``"sql"``."""

        return self._cell.mode

    @property
    def source(self) -> str:
        """Source text of the cell."""

        return self._cell.source

    @property
    def display(self) -> bool:
        """Whether the cell displays its value implicitly."""

        return self._cell.display

    @property
    def pinned(self) -> bool:
        """Whether views can show the cell's source."""

        return self._cell.pinned

    @property
    def output(self) -> str | None:
        """Name that a Markdown, HTML, or SQL cell gives to its value."""

        return self._cell.output

    @property
    def database(self) -> str | None:
        """Database that a SQL cell queries."""

        return self._cell.database

    @property
    def format(self) -> str | None:
        """Output format of a server-side cell."""

        return self._cell.format

    @property
    def since(self) -> str | float | None:
        """Oldest acceptable time of a cached SQL result."""

        return self._cell.since

    @property
    def _analysis(self) -> CellAnalysis:
        return self._owner._model.inspection.analysis[self._index]

    @property
    def defines(self) -> tuple[str, ...]:
        """Variables that the cell defines."""

        return self._analysis.defines

    @property
    def references(self) -> tuple[str, ...]:
        """Variables that the cell reads."""

        return self._analysis.references

    @property
    def files(self) -> tuple[str, ...]:
        """Attachment names that the cell opens."""

        return self._analysis.files

    @property
    def urls(self) -> tuple[str, ...]:
        """Literal URLs that the cell passes to ``fetch`` or a D3 loader."""

        return self._analysis.urls

    @property
    def databases(self) -> tuple[str, ...]:
        """Names that the cell passes to ``DatabaseClient``."""

        return self._analysis.databases

    @property
    def secrets(self) -> tuple[str, ...]:
        """Names that the cell passes to ``Secret``."""

        return self._analysis.secrets

    @property
    def imports(self) -> tuple[ImportInfo, ...]:
        """Imports that the cell declares."""

        return self._analysis.imports

    @property
    def error(self) -> str | None:
        """Syntax or analysis error, or ``None`` for valid source."""

        return self._analysis.error

    def upstream(self, *, transitive: bool = True) -> tuple[NotebookCell, ...]:
        """Return the cells that this cell depends on."""

        return self._neighbors(upstream=True, transitive=transitive)

    def downstream(self, *, transitive: bool = True) -> tuple[NotebookCell, ...]:
        """Return the cells that depend on this cell."""

        return self._neighbors(upstream=False, transitive=transitive)

    def _neighbors(
        self, *, upstream: bool, transitive: bool
    ) -> tuple[NotebookCell, ...]:
        indexes = self._owner.graph._reachable(
            self._index, upstream=upstream, transitive=transitive
        )
        return tuple(self._owner.cells[index] for index in indexes)

    @property
    def data(self) -> DataReference:
        """The cell's value, shorthand for ``notebook.data[cell]``."""

        return self._owner.data[self]

    def __repr__(self) -> str:
        return f"NotebookCell({self.key or self.index!r}, mode={self.mode!r})"


class Cells(Sequence[NotebookCell]):
    """Notebook cells in order, selected by key, position, or slice."""

    def __init__(self, cells: Iterable[NotebookCell]) -> None:
        self._cells = tuple(cells)
        self._by_key = {cell.key: cell for cell in self._cells if cell.key is not None}

    @overload
    def __getitem__(self, key: str | int) -> NotebookCell: ...
    @overload
    def __getitem__(self, key: slice) -> tuple[NotebookCell, ...]: ...
    def __getitem__(
        self, key: str | int | slice
    ) -> NotebookCell | tuple[NotebookCell, ...]:
        if not isinstance(key, str):
            return self._cells[key]
        if key not in self._by_key:
            raise unknown_name("cell key", key, self._by_key)
        return self._by_key[key]

    def __len__(self) -> int:
        return len(self._cells)

    def __contains__(self, value: object) -> bool:
        return value in (self._by_key if isinstance(value, str) else self._cells)

    def keys(self) -> tuple[str, ...]:
        """Return the keys of the keyed cells."""

        return tuple(self._by_key)

    def __repr__(self) -> str:
        return f"Cells({[cell.key or cell.index for cell in self]!r})"
