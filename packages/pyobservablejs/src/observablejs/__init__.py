"""Python API for embedding Observable JavaScript notebooks."""

from importlib.metadata import version as _version

from . import errors, types
from ._cells import Cell, html, js, md, ojs, sql, tsx
from ._notebook import Notebook
from ._notebook_cells import NotebookCell
from ._themes import NOTEBOOK_THEMES
from ._view import NotebookView

__version__ = _version("pyobservablejs")

__all__ = [
    "NOTEBOOK_THEMES",
    "Cell",
    "Notebook",
    "NotebookCell",
    "NotebookView",
    "errors",
    "html",
    "js",
    "md",
    "ojs",
    "sql",
    "tsx",
    "types",
]


def __dir__() -> list[str]:
    return sorted(__all__)
