"""References to evaluated notebook values.

A reference names a value and the part of it to read. Its conversions evaluate
the cells that produce the value and return it as a Python object or dataframe.
"""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import (
    TYPE_CHECKING,
    Any,
    Generic,
    Literal,
    Protocol,
    Self,
    TypeVar,
    overload,
)

from . import _conversions as convert
from . import errors
from ._attachment_names import is_url
from ._datasets import DataDescription, DatasetInfo, ReadFormat, decode_description
from ._lookup import unknown_name

if TYPE_CHECKING:
    import pandas
    import polars
    import pyarrow

    from ._analysis import NotebookAnalysis
    from ._evaluation_pool import EvaluationPool
    from ._execution import Evaluation
    from ._host import EngineName
    from ._notebook import Notebook
    from ._notebook_cells import NotebookCell
    from ._view import NotebookView
    from .types import CellSelector


@dataclasses.dataclass(frozen=True)
class DataSource:
    """An attachment or literal URL that a value is computed from."""

    kind: Literal["file", "url"]
    name: str | None
    url: str | None


@dataclasses.dataclass(frozen=True)
class Selection:
    """A value and the part of it to transfer."""

    target: str | NotebookCell | DatasetInfo
    path: tuple[str | int, ...] = ()
    columns: tuple[str, ...] | None = None
    start: int = 0
    stop: int | None = None

    def item(self, key: str | int) -> Selection:
        if self.columns is not None or self.start or self.stop is not None:
            raise TypeError("Index into a value before selecting columns or rows")
        if type(key) is int and key < 0:
            raise ValueError(
                "Value indexes must be non-negative. Read the value with to_python() to "
                "index from its end"
            )
        return dataclasses.replace(self, path=(*self.path, key))

    def select(self, columns: tuple[str, ...]) -> Selection:
        if not columns or not all(isinstance(column, str) for column in columns):
            raise TypeError(
                "select() takes column names as separate arguments, such as "
                "select('year', 'amount')"
            )
        return dataclasses.replace(self, columns=columns)

    def rows(self, rows: slice) -> Selection:
        bounds = (rows.start, rows.stop)
        if rows.step not in {None, 1} or any(
            bound is not None and (type(bound) is not int or bound < 0)
            for bound in bounds
        ):
            raise ValueError("Row slices take non-negative bounds and no step")
        start = self.start + (rows.start or 0)
        stops = [
            *([] if self.stop is None else [self.stop]),
            *([] if rows.stop is None else [self.start + rows.stop]),
        ]
        return dataclasses.replace(self, start=start, stop=min(stops, default=None))

    def request(
        self,
        notebook: Notebook,
        identity: object,
        generation: str | None,
        format: ReadFormat,
    ) -> dict[str, object]:
        """Return the wire form for one evaluation of ``notebook``."""

        options: dict[str, object] = {"format": format, "offset": self.start}
        if self.columns is not None:
            options["columns"] = list(self.columns)
        if self.stop is not None:
            options["limit"] = max(0, self.stop - self.start)
        selector: dict[str, object]
        if isinstance(self.target, DatasetInfo):
            if self.target._owner is not identity:
                raise ValueError("The dataset belongs to another notebook evaluation")
            if self.target.generation != generation:
                raise errors.StaleViewError(
                    "The dataset belongs to an expired notebook runtime"
                )
            selector = {"cell": self.target.cell.index}
            if self.target.name is not None:
                selector["name"] = self.target.name
            options["revision"] = self.target.revision
        elif isinstance(self.target, str):
            selector = {"name": self.target}
        else:
            if self.target._owner is not notebook:
                raise ValueError("The cell belongs to another notebook")
            selector = {"cell": self.target.index}
        if self.path:
            selector["path"] = list(self.path)
        return {"selector": selector, "options": options}


def _unread(action: str) -> TypeError:
    return TypeError(
        f"A reference has no value to {action} until it is read. Call to_python() or "
        "another conversion first"
    )


class _Reference:
    """The value selection shared by synchronous and awaitable references."""

    def __init__(self, notebook: Notebook, selection: Selection) -> None:
        self._notebook = notebook
        self._selection = selection

    def __iter__(self) -> Iterator[Any]:
        raise _unread("iterate over")

    def __bool__(self) -> bool:
        raise _unread("test")

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, _Reference):
            raise _unread("compare")
        return (
            type(self) is type(other)
            and self._notebook is other._notebook
            and self._selection == other._selection
        )

    def __hash__(self) -> int:
        return hash((type(self), id(self._notebook), self._selection))

    def _with(self, selection: Selection) -> Self:
        raise NotImplementedError

    @property
    def name(self) -> str | None:
        """Variable name, or ``None`` for a cell or an anonymous dataset."""

        target = self._selection.target
        if isinstance(target, str):
            return target
        return target.name if isinstance(target, DatasetInfo) else None

    @property
    def cell(self) -> NotebookCell | None:
        """Cell that produces the value, once the notebook has been analyzed."""

        target = self._selection.target
        if isinstance(target, DatasetInfo):
            return target.cell
        if not isinstance(target, str):
            return target
        analysis = self._notebook._analysis_cache
        cells = analysis.defining_cells(target) if analysis is not None else ()
        return cells[0] if len(cells) == 1 else None

    @property
    def sources(self) -> tuple[DataSource, ...]:
        """Attachments and literal URLs in the cells that produce the value."""

        cell = self.cell
        return () if cell is None else _sources(self._notebook, cell)

    @overload
    def __getitem__(self, key: str | int) -> Self: ...
    @overload
    def __getitem__(self, key: slice) -> Self: ...
    def __getitem__(self, key: str | int | slice) -> Self:
        """Select a nested value by name or index, or a range of rows by slice."""

        if isinstance(key, slice):
            return self._with(self._selection.rows(key))
        if not isinstance(key, str) and type(key) is not int:
            raise TypeError("Select a value by name or index, or rows by slice")
        return self._with(self._selection.item(key))

    def select(self, *columns: str) -> Self:
        """Select columns of a dataset."""

        return self._with(self._selection.select(columns))

    def __repr__(self) -> str:
        selection = self._selection
        parts = [f"{type(self).__name__}({self.name or self.cell!r})"]
        parts.extend(f"[{key!r}]" for key in selection.path)
        if selection.columns is not None:
            parts.append(f".select({', '.join(map(repr, selection.columns))})")
        if selection.start or selection.stop is not None:
            stop = "" if selection.stop is None else selection.stop
            parts.append(f"[{selection.start or ''}:{stop}]")
        return "".join(parts)


class DataReference(_Reference):
    """A value that the headless engine evaluates when a conversion reads it."""

    def __init__(
        self,
        data: NotebookData,
        selection: Selection,
        evaluation: Evaluation | None = None,
    ) -> None:
        super().__init__(data._notebook, selection)
        self._data = data
        self._evaluation = evaluation

    def _with(self, selection: Selection) -> DataReference:
        return DataReference(self._data, selection, self._evaluation)

    def _read(self, format: ReadFormat, timeout: float | None) -> Any:
        evaluation = self._evaluation or self._data._evaluate(self._selection, timeout)
        return evaluation.read(self._selection, format, timeout=timeout)

    def to_python(self, *, timeout: float | None = 30) -> Any:
        """Return a detached Python scalar, list, dictionary, or bytes."""

        return self._read("python", timeout)

    def to_polars(self, *, timeout: float | None = 30) -> polars.DataFrame:
        """Return a Polars dataframe."""

        convert.require_library("polars")
        return convert.polars_frame(self._read("arrow", timeout))

    def to_pandas(self, *, timeout: float | None = 30) -> pandas.DataFrame:
        """Return a pandas dataframe with PyArrow-backed columns."""

        convert.require_library("pandas", "pyarrow")
        return convert.pandas_frame(self._read("arrow", timeout))

    def to_arrow(self, *, timeout: float | None = 30) -> pyarrow.Table:
        """Return a PyArrow table."""

        convert.require_library("pyarrow")
        return convert.arrow_table(self._read("arrow", timeout))

    def describe(self, *, timeout: float | None = 30) -> DataDescription:
        """Evaluate the value and return its shape without transferring it."""

        evaluation = self._evaluation or self._data._evaluate(self._selection, timeout)
        return decode_description(evaluation.describe(self._selection, timeout=timeout))


class _AsyncSource(Protocol):
    """An evaluation that awaitable references read from."""

    @property
    def _notebook(self) -> Notebook: ...

    async def _read(
        self, selection: Selection, format: ReadFormat, timeout: float | None
    ) -> Any: ...

    async def _describe(
        self, selection: Selection, timeout: float | None
    ) -> object: ...


class AsyncDataReference(_Reference):
    """A value read from a displayed view, or from the engine without blocking."""

    def __init__(self, source: _AsyncSource, selection: Selection) -> None:
        super().__init__(source._notebook, selection)
        self._source = source

    def _with(self, selection: Selection) -> AsyncDataReference:
        return AsyncDataReference(self._source, selection)

    async def _convert(
        self, converter: Callable[[bytes], Any], timeout: float | None
    ) -> Any:
        data = await self._source._read(self._selection, "arrow", timeout)
        return await asyncio.to_thread(converter, data)

    async def to_python(self, *, timeout: float | None = 30) -> Any:
        """Return a detached Python scalar, list, dictionary, or bytes."""

        return await self._source._read(self._selection, "python", timeout)

    async def to_polars(self, *, timeout: float | None = 30) -> polars.DataFrame:
        """Return a Polars dataframe."""

        convert.require_library("polars")
        return await self._convert(convert.polars_frame, timeout)

    async def to_pandas(self, *, timeout: float | None = 30) -> pandas.DataFrame:
        """Return a pandas dataframe with PyArrow-backed columns."""

        convert.require_library("pandas", "pyarrow")
        return await self._convert(convert.pandas_frame, timeout)

    async def to_arrow(self, *, timeout: float | None = 30) -> pyarrow.Table:
        """Return a PyArrow table."""

        convert.require_library("pyarrow")
        return await self._convert(convert.arrow_table, timeout)

    async def describe(self, *, timeout: float | None = 30) -> DataDescription:
        """Return the value's shape without transferring it."""

        return decode_description(
            await self._source._describe(self._selection, timeout)
        )


Reference_co = TypeVar("Reference_co", bound=_Reference, covariant=True)


class DatasetCollection(Sequence[Reference_co], Generic[Reference_co]):
    """Discovered datasets, selected by variable name or position."""

    def __init__(self, values: Sequence[Reference_co]) -> None:
        self._values = tuple(values)

    @overload
    def __getitem__(self, key: str | int) -> Reference_co: ...
    @overload
    def __getitem__(self, key: slice) -> tuple[Reference_co, ...]: ...
    def __getitem__(
        self, key: str | int | slice
    ) -> Reference_co | tuple[Reference_co, ...]:
        if not isinstance(key, str):
            return self._values[key]
        for value in self._values:
            if value.name == key:
                return value
        raise unknown_name("dataset", key, self.keys())

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> Iterator[Reference_co]:
        return iter(self._values)

    def __contains__(self, value: object) -> bool:
        return value in (self.keys() if isinstance(value, str) else self._values)

    def keys(self) -> tuple[str, ...]:
        """Return the names of the named datasets."""

        return tuple(value.name for value in self._values if value.name is not None)

    def __repr__(self) -> str:
        return f"Datasets({list(self.keys())!r})"


@dataclasses.dataclass(frozen=True)
class DataCatalog(Generic[Reference_co]):
    """Datasets that an evaluation produced, and the failures beside them."""

    datasets: DatasetCollection[Reference_co]
    errors: tuple[errors.Diagnostic, ...]
    pending: bool = False


class NotebookData(Mapping[str, DataReference]):
    """Values that the notebook computes, by variable name.

    Iteration and lookup analyze the source. Conversions evaluate the cells that
    a value needs, in an engine that the notebook keeps until it closes. Select a
    cell handle to read a cell that defines no variable.
    """

    def __init__(self, notebook: Notebook, pool: EvaluationPool) -> None:
        self._notebook = notebook
        self._pool = pool

    def using(
        self,
        *,
        engine: EngineName = "embedded",
        network: bool | Sequence[str] = True,
    ) -> NotebookData:
        """Read through another engine or network policy.

        Each configuration keeps its own engine, which later calls reuse.
        """

        return NotebookData(self._notebook, self._notebook._pool(engine, network))

    @property
    def aio(self) -> AsyncNotebookData:
        """The same values with awaitable conversions."""

        return AsyncNotebookData(self)

    def __getitem__(self, key: str | NotebookCell) -> DataReference:
        return DataReference(self, _target(self._notebook, key))

    def __iter__(self) -> Iterator[str]:
        return iter(self._notebook.graph.defines)

    def __len__(self) -> int:
        return len(self._notebook.graph.defines)

    def __contains__(self, key: object) -> bool:
        return key in self._notebook.graph.defines

    def _cell_indexes(self, selection: Selection) -> tuple[int, ...]:
        target = selection.target
        cell = (
            _defining_cell(self._notebook, self._notebook._analyze(), target)
            if isinstance(target, str)
            else target.cell
            if isinstance(target, DatasetInfo)
            else target
        )
        return (cell.index,)

    def _evaluate(self, selection: Selection, timeout: float | None) -> Evaluation:
        return self._pool.acquire(
            self._cell_indexes(selection), timeout, reuse_enclosing=True
        )

    def discover(
        self, *selectors: CellSelector, timeout: float | None = 30
    ) -> DataCatalog[DataReference]:
        """Evaluate the selected cells, or all cells, and list their datasets.

        A failing cell adds to ``errors`` and leaves other datasets available.
        """

        evaluation = self._pool.acquire(self._notebook._indexes(selectors), timeout)
        evaluation.discover(timeout=timeout)
        return DataCatalog(
            DatasetCollection(
                [
                    DataReference(self, Selection(dataset), evaluation)
                    for dataset in evaluation.datasets
                ]
            ),
            evaluation.diagnostics,
            evaluation.state.pending,
        )

    def __repr__(self) -> str:
        return f"NotebookData({self._notebook!r})"


class AsyncNotebookData:
    """Notebook values whose conversions run without blocking the event loop."""

    def __init__(
        self, data: NotebookData, evaluation: Evaluation | None = None
    ) -> None:
        self._data = data
        self._notebook = data._notebook
        self._evaluation = evaluation

    def __getitem__(self, key: str | NotebookCell) -> AsyncDataReference:
        return AsyncDataReference(self, Selection(_key(key)))

    async def _evaluate(
        self, selection: Selection, timeout: float | None
    ) -> Evaluation:
        if self._evaluation is not None:
            return self._evaluation
        await self._notebook._analyze_async()
        return await self._data._pool.acquire_async(
            self._data._cell_indexes(selection), timeout, reuse_enclosing=True
        )

    async def _read(
        self, selection: Selection, format: ReadFormat, timeout: float | None
    ) -> Any:
        evaluation = await self._evaluate(selection, timeout)
        return await evaluation.read_async(selection, format, timeout=timeout)

    async def _describe(self, selection: Selection, timeout: float | None) -> object:
        evaluation = await self._evaluate(selection, timeout)
        return await evaluation.describe_async(selection, timeout=timeout)

    async def discover(
        self, *selectors: CellSelector, timeout: float | None = 30
    ) -> DataCatalog[AsyncDataReference]:
        """Evaluate the selected cells, or all cells, and list their datasets."""

        evaluation = await self._data._pool.acquire_async(
            self._notebook._indexes(selectors), timeout
        )
        await evaluation.discover_async(timeout=timeout)
        source = AsyncNotebookData(self._data, evaluation)
        return DataCatalog(
            DatasetCollection(
                [
                    AsyncDataReference(source, Selection(dataset))
                    for dataset in evaluation.datasets
                ]
            ),
            evaluation.diagnostics,
            evaluation.state.pending,
        )


class ViewData(Mapping[str, AsyncDataReference]):
    """Values in one displayed view, read from its browser.

    Iteration lists the variables that the view evaluates. It is empty until the
    browser has analyzed the notebook.
    """

    def __init__(self, view: NotebookView) -> None:
        self._view = view
        self._notebook = view.notebook

    def __getitem__(self, key: str | NotebookCell) -> AsyncDataReference:
        return AsyncDataReference(self, Selection(_key(key)))

    def __iter__(self) -> Iterator[str]:
        graph = self._view.graph
        return iter(() if graph is None else graph.defines)

    def __len__(self) -> int:
        return sum(1 for _ in self)

    def __contains__(self, key: object) -> bool:
        return key in tuple(self)

    async def _read(
        self, selection: Selection, format: ReadFormat, timeout: float | None
    ) -> Any:
        return await self._view._read(selection, format, timeout=timeout)

    async def _describe(self, selection: Selection, timeout: float | None) -> object:
        return await self._view._describe(selection, timeout=timeout)

    async def discover(
        self, *, timeout: float | None = 30
    ) -> DataCatalog[AsyncDataReference]:
        """List the datasets that the view has evaluated."""

        datasets, diagnostics, pending = await self._view._discover(timeout=timeout)
        return DataCatalog(
            DatasetCollection(
                [AsyncDataReference(self, Selection(item)) for item in datasets]
            ),
            diagnostics,
            pending,
        )

    def __repr__(self) -> str:
        return f"ViewData({list(self)!r})"


def _key(key: object) -> str | NotebookCell:
    from ._notebook_cells import NotebookCell

    if isinstance(key, NotebookCell) or (isinstance(key, str) and key):
        return key
    raise TypeError("Select notebook data by variable name or NotebookCell")


def _target(notebook: Notebook, key: object) -> Selection:
    target = _key(key)
    if isinstance(target, str):
        _defining_cell(notebook, notebook._analyze(), target)
    elif target._owner is not notebook:
        raise ValueError("The cell belongs to another notebook")
    return Selection(target)


def _defining_cell(
    notebook: Notebook, analysis: NotebookAnalysis, name: str
) -> NotebookCell:
    cells = analysis.defining_cells(name)
    if len(cells) == 1:
        return cells[0]
    if cells:
        raise KeyError(f"Several cells define {name!r}. Select one with data[cell]")
    if name in notebook.variables:
        raise KeyError(
            f"No cell defines {name!r}. Python sets it, so read notebook.variables[{name!r}]"
        )
    if name in notebook.cells and (error := notebook.cells[name].error):
        raise KeyError(f"{notebook.cells[name]!r} has an error: {error}")
    if name in notebook.cells:
        raise KeyError(
            f"No cell defines {name!r}. It is a cell key, so read "
            f"notebook.cells[{name!r}].data"
        )
    broken = next((cell for cell in notebook.cells if cell.error), None)
    note = f". {broken!r} has an error: {broken.error}" if broken else ""
    raise unknown_name("notebook variable", name, analysis.graph.defines, note=note)


def _sources(notebook: Notebook, cell: NotebookCell) -> tuple[DataSource, ...]:
    registered = notebook.state.files
    cells = sorted((cell, *cell.upstream()), key=lambda item: item.index)
    return tuple(
        dict.fromkeys(
            [
                *(
                    DataSource(
                        "file",
                        name,
                        registered[name]["url"]
                        if name in registered
                        else name
                        if is_url(name)
                        else None,
                    )
                    for item in cells
                    for name in item.files
                ),
                *(DataSource("url", None, url) for item in cells for url in item.urls),
            ]
        )
    )
