"""Public type contracts for pyobservablejs.

Import this module through ``observablejs.types`` when annotating advanced
inputs or synchronized state.
"""

from __future__ import annotations

import dataclasses
import pathlib
from collections.abc import Mapping, Sequence
from types import MappingProxyType
from typing import (
    TYPE_CHECKING,
    Literal,
    TypeAlias,
    TypedDict,
    TypeVar,
    Union,
    overload,
)

from ._analysis import ImportBinding, ImportInfo
from ._data import AsyncDataReference, DataCatalog, DataReference, DataSource
from ._datasets import ColumnInfo, DataDescription, DatasetInfo
from ._file_access import AsyncFileReference, FileReference
from ._graph import DependencyEdge, NotebookGraph
from .errors import DiagnosticCell, ErrorDetail, Origin

if TYPE_CHECKING:
    from ._cells import Cell
    from ._notebook_cells import NotebookCell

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
CellSelector: TypeAlias = Union[str, "Cell", "NotebookCell"]

NotebookTheme: TypeAlias = Literal[
    "air",
    "coffee",
    "cotton",
    "deep-space",
    "glacier",
    "ink",
    "midnight",
    "near-midnight",
    "ocean-floor",
    "parchment",
    "slate",
    "stark",
    "sun-faded",
]


class ThemePair(TypedDict):
    """Notebook Kit themes for light and dark color schemes."""

    light: NotebookTheme
    dark: NotebookTheme


Theme: TypeAlias = NotebookTheme | ThemePair
ThemeSnapshot: TypeAlias = (
    NotebookTheme | Mapping[Literal["light", "dark"], NotebookTheme]
)


class _OptionalFileSpec(TypedDict, total=False):
    mimeType: str
    lastModified: int
    size: int


class FileSpec(_OptionalFileSpec):
    """Browser file attachment metadata with a required URL."""

    url: str


FileInput: TypeAlias = Union[str, pathlib.Path, FileSpec, "FileSnapshot"]


_DefaultT = TypeVar("_DefaultT")


class FileSnapshot(Mapping[str, str | int]):
    """Read-only normalized file record from ``Notebook.state``."""

    @overload
    def __getitem__(self, key: Literal["url", "mimeType"]) -> str: ...

    @overload
    def __getitem__(self, key: Literal["lastModified", "size"]) -> int: ...

    @overload
    def __getitem__(self, key: str) -> str | int: ...

    def __getitem__(self, key: str) -> str | int:
        raise NotImplementedError

    @overload
    def get(
        self, key: Literal["url", "mimeType"], default: None = None, /
    ) -> str | None: ...

    @overload
    def get(
        self, key: Literal["url", "mimeType"], default: _DefaultT, /
    ) -> str | _DefaultT: ...

    @overload
    def get(
        self, key: Literal["lastModified", "size"], default: None = None, /
    ) -> int | None: ...

    @overload
    def get(
        self, key: Literal["lastModified", "size"], default: _DefaultT, /
    ) -> int | _DefaultT: ...

    @overload
    def get(self, key: object, default: None = None, /) -> str | int | None: ...

    @overload
    def get(self, key: object, default: _DefaultT, /) -> str | int | _DefaultT: ...

    def get(
        self, key: object, default: _DefaultT | None = None, /
    ) -> str | int | _DefaultT | None:
        if not isinstance(key, str):
            return default
        try:
            return self[key]
        except KeyError:
            return default


class ObservableSource(TypedDict, total=False):
    """Source record embedded in ObservableHQ node data."""

    name: str
    type: str
    dialect: str


class ObservableDisplay(TypedDict, total=False):
    """Display configuration embedded in ObservableHQ node data."""

    mode: str


class ObservableData(TypedDict, total=False):
    """Data configuration embedded in an ObservableHQ node."""

    source: ObservableSource
    operations: Mapping[str, object]
    config: Mapping[str, object]
    display: ObservableDisplay


class ObservableNode(TypedDict, total=False):
    """One classic Observable document node."""

    id: int | str
    mode: str
    value: object
    name: str | None
    pinned: bool
    hidden: bool
    database: str
    format: str
    output: str
    data: ObservableData


class ObservableFile(TypedDict, total=False):
    """One classic Observable attachment record."""

    name: str
    download_url: str
    mime_type: str
    size: int
    create_time: str


class ObservableAttachment(TypedDict, total=False):
    """One attachment from a native Observable notebook model."""

    id: str
    name: str
    href: str
    type: str
    lastModified: int | float
    size: int


class ObservableCell(TypedDict, total=False):
    """One native Observable Notebook Kit cell."""

    id: int
    mode: CellMode
    value: str
    pinned: bool
    hidden: bool
    output: str
    database: str
    format: str
    since: str | int | float


class ObservableBody(TypedDict, total=False):
    """Native notebook source embedded in a public Observable page."""

    title: str
    cells: Sequence[ObservableCell]
    files: Sequence[ObservableAttachment]
    stdlib: Literal["1", "2"]
    theme: Theme
    titling: str


class ObservableResolution(TypedDict):
    """A classic notebook dependency or standard-library resolution."""

    type: str
    specifier: str
    value: str


class _ObservableDocumentMetadata(TypedDict, total=False):
    """Identity shared by Observable source records."""

    id: str
    version: int
    latest_version: int
    title: str


class ObservableClassicDocument(_ObservableDocumentMetadata, total=False):
    """Classic Observable source with document nodes."""

    nodes: Sequence[ObservableNode]
    files: Sequence[ObservableFile]
    stdlib: Literal["1", "2"]
    theme: Theme
    resolutions: Sequence[ObservableResolution]


class ObservableNotebookModel(_ObservableDocumentMetadata, ObservableBody):
    """Native Observable source with Notebook Kit cells."""


class ObservablePageDocument(_ObservableDocumentMetadata, total=False):
    """Public-page metadata containing a native notebook body."""

    body: ObservableBody


ObservableDocument: TypeAlias = (
    ObservableClassicDocument | ObservableNotebookModel | ObservablePageDocument
)


CellStatus: TypeAlias = Literal["pending", "success", "error"]
ErrorPhase: TypeAlias = Literal[
    "analysis",
    "evaluation",
    "rendering",
    "serialization",
    "transport",
]


@dataclasses.dataclass(frozen=True)
class BrowserErrorValue:
    """JavaScript ``Error`` returned as a successful cell value."""

    name: str
    message: str


@dataclasses.dataclass(frozen=True)
class CellError:
    """Structured failure produced while evaluating one cell output."""

    name: str
    message: str
    phase: ErrorPhase
    variable: str | None = None
    origin: Origin | None = None
    component: str | None = None
    operation: str | None = None
    stack: str | None = None
    cause: ErrorDetail | None = None
    cell: DiagnosticCell | None = None


@dataclasses.dataclass(frozen=True)
class ViewError:
    """Structured failure that prevented a view from evaluating cells."""

    name: str
    message: str
    phase: ErrorPhase
    origin: Origin | None = None
    component: str | None = None
    operation: str | None = None
    stack: str | None = None
    cause: ErrorDetail | None = None
    cell: DiagnosticCell | None = None


@dataclasses.dataclass(frozen=True)
class CellResult:
    """Outcome of one displayed cell at an input revision."""

    cell: NotebookCell
    revision: int
    status: CellStatus
    values: Mapping[str, object]
    errors: tuple[CellError, ...] = ()


# Compared by identity: Python calls 1 and True equal, and traitlets would keep
# such a change from observers.
@dataclasses.dataclass(frozen=True, eq=False)
class NotebookState:
    """Read-only snapshot of what Python supplies to a notebook."""

    variables: Mapping[str, object]
    files: Mapping[str, FileSnapshot]
    theme: ThemeSnapshot | None


@dataclasses.dataclass(frozen=True)
class ViewState:
    """Read-only snapshot of what a view has evaluated.

    ``results`` holds one record for each displayed cell, in notebook order.
    """

    input_revision: int | None = None
    settled_revision: int | None = None
    pending: bool = False
    results: tuple[CellResult, ...] = ()
    errors: tuple[ViewError, ...] = ()

    @property
    def settled(self) -> bool:
        """Whether every displayed cell has a result for the latest inputs."""

        return (
            self.input_revision is not None
            and not self.pending
            and self.settled_revision == self.input_revision
        )

    @property
    def values(self) -> Mapping[str, object]:
        """Values of the displayed cells by variable name.

        A cell that displays a value without defining a variable uses its key.
        """

        return MappingProxyType(
            {
                name: value
                for result in self.results
                for name, value in result.values.items()
            }
        )

    def result(self, selector: CellSelector) -> CellResult:
        """Return the record of one displayed cell."""

        if not self.results:
            raise KeyError(f"No result for {selector!r}. The view has not started")
        cell = self.results[0].cell._owner._cell(selector)
        for result in self.results:
            if result.cell is cell:
                return result
        raise KeyError(f"The view does not display {selector!r}")


__all__ = [
    "AsyncDataReference",
    "AsyncFileReference",
    "BrowserErrorValue",
    "CellError",
    "CellFormat",
    "CellMode",
    "CellResult",
    "CellSelector",
    "CellStatus",
    "ColumnInfo",
    "DataCatalog",
    "DataDescription",
    "DataReference",
    "DataSource",
    "DatasetInfo",
    "DependencyEdge",
    "ErrorPhase",
    "FileInput",
    "FileReference",
    "FileSnapshot",
    "FileSpec",
    "ImportBinding",
    "ImportInfo",
    "NotebookGraph",
    "NotebookState",
    "NotebookTheme",
    "ObservableAttachment",
    "ObservableBody",
    "ObservableCell",
    "ObservableClassicDocument",
    "ObservableData",
    "ObservableDisplay",
    "ObservableDocument",
    "ObservableFile",
    "ObservableNode",
    "ObservableNotebookModel",
    "ObservablePageDocument",
    "ObservableResolution",
    "ObservableSource",
    "Theme",
    "ThemePair",
    "ThemeSnapshot",
    "ViewError",
    "ViewState",
]
