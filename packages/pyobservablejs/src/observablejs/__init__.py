"""Python API for embedding Observable JavaScript notebooks."""

from typing import TYPE_CHECKING

from . import errors, types
from ._cells import Cell, html, js, md, ojs, sql, tsx
from ._notebook import Notebook
from ._notebook_cells import NotebookCell
from ._themes import NOTEBOOK_THEMES

if TYPE_CHECKING:
    from ._view import NotebookView

    __version__: str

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


def __getattr__(name: str) -> object:
    # The widget stack imports IPython, which evaluation without a view never needs.
    if name == "NotebookView":
        from ._view import NotebookView

        return NotebookView
    if name == "__version__":
        from importlib.metadata import version

        return version("pyobservablejs")
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(__all__)
