"""Python API for embedding Observable JavaScript notebooks."""

from importlib.metadata import version as _version

from . import errors, types
from ._cells import Cell, html, js, md, ojs, sql, tsx
from ._factories import (
    view_from_code,
    view_from_html,
    view_from_observablehq,
    view_from_observablehq_document,
)
from ._graph import CellInfo, DependencyEdge, NotebookGraph
from ._notebook import Notebook, NotebookCell
from ._themes import NOTEBOOK_THEMES
from ._view import NotebookView

__version__ = _version("pyobservablejs")

__all__ = [
    "NOTEBOOK_THEMES",
    "Cell",
    "CellInfo",
    "DependencyEdge",
    "Notebook",
    "NotebookCell",
    "NotebookGraph",
    "NotebookView",
    "errors",
    "html",
    "js",
    "md",
    "ojs",
    "sql",
    "tsx",
    "types",
    "view_from_code",
    "view_from_html",
    "view_from_observablehq",
    "view_from_observablehq_document",
]


def __dir__() -> list[str]:
    return sorted(__all__)
