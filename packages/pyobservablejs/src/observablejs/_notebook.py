"""The notebook controller: definition, Python variables, and namespaces."""

from __future__ import annotations

import math
import pathlib
import sys
from collections.abc import Iterable, Iterator, Mapping, MutableMapping, Sequence
from typing import TYPE_CHECKING, Any, Self, cast

import traitlets

from ._cells import Cell, NotebookCellInput
from ._controller import NotebookController
from ._data import NotebookData, Selection
from ._evaluation_pool import EvaluationPool
from ._file_access import Files
from ._host import EngineName, Network, validate_network
from ._imports import import_models
from ._lookup import unknown_name
from ._model import (
    NotebookModel,
    notebook_model_from_cells,
    notebook_model_from_html,
)
from ._notebook_cells import Cells, NotebookCell
from ._observable_fetch import fetch_observablehq_document
from ._observable_model import notebook_model_from_observablehq_document
from ._serialize import RuntimeProfile
from ._variables import VariableSnapshot, freeze_value
from .types import (
    CellSelector,
    FileInput,
    FileSnapshot,
    NotebookState,
    ObservableDocument,
    Theme,
    ThemeSnapshot,
)

if TYPE_CHECKING:
    from _typeshed import SupportsKeysAndGetItem

    from ._analysis import NotebookAnalysis
    from ._graph import NotebookGraph
    from ._view import NotebookView
    from ._widget_session import _NotebookSession


def _wrap_marimo(instance: Any) -> Any:
    # A marimo notebook has imported marimo already. Elsewhere the import is slow.
    marimo = sys.modules.get("marimo")
    if marimo is not None and marimo.running_in_notebook():
        return marimo.ui.anywidget(instance)
    return instance


class Variables(MutableMapping[str, object]):
    """Python values that the notebook reads as JavaScript variables.

    Assigning, deleting, and ``update`` change every open view and later
    evaluation. ``update`` sends all of its names as one change. Lookup returns a
    detached read-only copy of the value.
    """

    def __init__(self, notebook: Notebook) -> None:
        self._notebook = notebook

    def __getitem__(self, name: str) -> object:
        values = self._notebook.state.variables
        if name not in values:
            raise unknown_name("Python variable", name, values)
        return values[name]

    def __setitem__(self, name: str, value: object) -> None:
        self.update({name: value})

    def __delitem__(self, name: str) -> None:
        if name not in self:
            raise unknown_name("Python variable", name, self)
        if self._notebook._controller.release_variable(name):
            self._notebook._publish_variables()

    def __iter__(self) -> Iterator[str]:
        return iter(self._notebook.state.variables)

    def __len__(self) -> int:
        return len(self._notebook.state.variables)

    def update(
        self,
        values: SupportsKeysAndGetItem[str, object] | Iterable[tuple[str, object]] = (),
        /,
        **named: object,
    ) -> None:
        """Set several variables as one change."""

        controller = self._notebook._controller
        if controller.set_variables(dict(values, **named)):
            self._notebook._publish_variables()

    def clear(self) -> None:
        """Release every name to the notebook."""

        self._replace({})

    def _replace(self, values: Mapping[str, object]) -> None:
        if self._notebook._controller.replace_variables(values):
            self._notebook._publish_variables()

    def __repr__(self) -> str:
        return f"Variables({list(self)!r})"


class Notebook(traitlets.HasTraits):
    """An Observable notebook that Python can build, display, and compute with.

    ``cells``, ``graph``, ``data``, ``files``, and ``variables`` expose its parts.
    Displaying the notebook, or ``view()``, renders it in the browser.
    ``state`` is a read-only snapshot trait for reactive environments.
    """

    state: NotebookState = cast(Any, traitlets.Any(read_only=True))

    def __init__(
        self,
        *cells: NotebookCellInput,
        title: str = "Untitled",
        theme: Theme | None = None,
        variables: Mapping[str, object] | None = None,
        files: Mapping[str, FileInput] | None = None,
        imports: Mapping[str, Notebook] | None = None,
        base_path: str | pathlib.Path | None = None,
        show_pinned_source: bool = False,
    ) -> None:
        """Create a notebook from cells written in Python.

        A notebook without a ``theme`` matches the colors and font of the page
        around it.
        ``variables`` sets JavaScript names from Python. ``files`` provides
        ``FileAttachment`` names, with relative paths resolved against
        ``base_path``. ``imports`` provides notebooks by the specifier that a cell
        imports, such as ``"@user/notebook"``.
        """

        self._initialize(
            notebook_model_from_cells(
                cells, title=title, theme=theme, files=files, base_path=base_path
            ),
            imports=imports,
            variables=variables,
            show_pinned_source=show_pinned_source,
        )

    @classmethod
    def from_file(
        cls,
        path: str | pathlib.Path,
        *,
        variables: Mapping[str, object] | None = None,
        files: Mapping[str, FileInput] | None = None,
        imports: Mapping[str, Notebook] | None = None,
        show_pinned_source: bool = False,
    ) -> Notebook:
        """Load a Notebook Kit HTML file with the local files it refers to.

        Relative JavaScript imports, ``FileAttachment`` files, and ``file:``
        databases are embedded from the file's directory.
        """

        path = pathlib.Path(path).expanduser()
        return cls.from_html(
            path.read_text(encoding="utf-8"),
            base_path=path.parent,
            variables=variables,
            files=files,
            imports=imports,
            show_pinned_source=show_pinned_source,
        )

    @classmethod
    def from_html(
        cls,
        source: str,
        *,
        base_path: str | pathlib.Path | None = None,
        variables: Mapping[str, object] | None = None,
        files: Mapping[str, FileInput] | None = None,
        imports: Mapping[str, Notebook] | None = None,
        show_pinned_source: bool = False,
    ) -> Notebook:
        """Create a notebook from Notebook Kit HTML text.

        ``base_path`` is the directory of the source. Setting it embeds the local
        files that the source refers to.
        """

        return cls._from_model(
            notebook_model_from_html(source, files=files, base_path=base_path),
            imports=imports,
            variables=variables,
            show_pinned_source=show_pinned_source,
        )

    @classmethod
    def from_observablehq(
        cls,
        specifier: str,
        *,
        variables: Mapping[str, object] | None = None,
        files: Mapping[str, FileInput] | None = None,
        imports: Mapping[str, Notebook] | None = None,
        show_pinned_source: bool = False,
        timeout: float | None = 30,
    ) -> Notebook:
        """Fetch a public notebook from ObservableHQ."""

        return cls.from_observablehq_document(
            fetch_observablehq_document(specifier, timeout=timeout),
            variables=variables,
            files=files,
            imports=imports,
            show_pinned_source=show_pinned_source,
        )

    @classmethod
    def from_observablehq_document(
        cls,
        document: ObservableDocument,
        *,
        title: str | None = None,
        variables: Mapping[str, object] | None = None,
        files: Mapping[str, FileInput] | None = None,
        imports: Mapping[str, Notebook] | None = None,
        show_pinned_source: bool = False,
    ) -> Notebook:
        """Create a notebook from an ObservableHQ document.

        Accepts classic documents and Notebook Kit documents.
        """

        notebook = cls._from_model(
            notebook_model_from_observablehq_document(
                document, title=title, files=files
            ),
            imports=imports,
            variables=variables,
            show_pinned_source=show_pinned_source,
        )
        notebook._source_document = freeze_value(document)
        return notebook

    @classmethod
    def _from_model(
        cls,
        model: NotebookModel,
        *,
        imports: Mapping[str, Notebook] | None = None,
        variables: Mapping[str, object] | None,
        show_pinned_source: bool,
    ) -> Notebook:
        notebook = cls.__new__(cls)
        notebook._initialize(
            model,
            imports=imports,
            variables=variables,
            show_pinned_source=show_pinned_source,
        )
        return notebook

    def _initialize(
        self,
        model: NotebookModel,
        *,
        imports: Mapping[str, Notebook] | None,
        variables: Mapping[str, object] | None,
        show_pinned_source: bool,
    ) -> None:
        traitlets.HasTraits.__init__(self)
        self._model = model.with_imports(import_models(imports))
        self._nodes = model.nodes
        self._controller = NotebookController(
            model, variables=variables, show_pinned_source=show_pinned_source
        )
        self._source_document: Mapping[str, object] | None = None
        self._analysis_cache: NotebookAnalysis | None = None
        self._pools: dict[tuple[EngineName, Network], EvaluationPool] = {}
        self._session: _NotebookSession | None = None
        self._cells = Cells(
            [NotebookCell._create(self, index) for index in range(len(model.nodes))]
        )
        self._variables = Variables(self)
        self._files = Files(self)
        self._data = NotebookData(self, self._pool("embedded", True))
        self.set_trait(
            "state",
            NotebookState(
                variables=VariableSnapshot(self._controller.revision.variables),
                files=cast(
                    Mapping[str, FileSnapshot], freeze_value(dict(model.attachments))
                ),
                theme=freeze_value(self._controller.theme),
            ),
        )

    def _publish_variables(self) -> None:
        variables = VariableSnapshot(
            self._controller.revision.variables,
            cast(VariableSnapshot, self.state.variables),
        )
        self.set_trait(
            "state", NotebookState(variables, self.state.files, self.state.theme)
        )

    @property
    def title(self) -> str:
        """Notebook title."""

        return self._model.title

    @property
    def runtime_profile(self) -> RuntimeProfile:
        """Standard library in use: ``"notebook-kit"`` or classic ``"observable"``."""

        return self._model.runtime_profile

    @property
    def source_document(self) -> Mapping[str, object] | None:
        """The ObservableHQ document that the notebook was created from, if any."""

        return self._source_document

    @property
    def theme(self) -> ThemeSnapshot | None:
        """Notebook Kit theme, or ``None`` to match the page around the notebook.

        Assign it to restyle every open view.
        """

        return self.state.theme

    @theme.setter
    def theme(self, value: Theme | None) -> None:
        previous = self._controller.theme
        self._controller.theme = value
        if previous != self._controller.theme:
            self.set_trait(
                "state",
                NotebookState(
                    self.state.variables,
                    self.state.files,
                    freeze_value(self._controller.theme),
                ),
            )

    @property
    def variables(self) -> Variables:
        """Python values that the notebook reads, as a mutable mapping.

        Assign a mapping to replace every value at once.
        """

        return self._variables

    @variables.setter
    def variables(self, values: Mapping[str, object]) -> None:
        self._variables._replace(dict(values))

    @property
    def cells(self) -> Cells:
        """Cells in notebook order, selected by key or position."""

        return self._cells

    @property
    def graph(self) -> NotebookGraph:
        """Dependencies between cells, from static analysis of the source."""

        return self._analyze().graph

    @property
    def data(self) -> NotebookData:
        """Values that the notebook computes, evaluated when they are read."""

        return self._data

    @property
    def files(self) -> Files:
        """Attachments by name."""

        return self._files

    def view(
        self, *selectors: CellSelector, capture_state: bool = True
    ) -> NotebookView:
        """Create a view of the selected cells, or of the whole notebook.

        Selectors are cell keys, keyed ``Cell`` objects, or handles from
        ``cells``. The view evaluates their dependencies and shows the selected
        cells in notebook order. In marimo the result is a UI element.

        ``capture_state=False`` skips sending evaluated values to Python, which
        leaves ``view.state`` empty.
        """

        from ._view import NotebookView

        self._controller._require_open()
        if not isinstance(capture_state, bool):
            raise TypeError("capture_state must be a boolean")
        return _wrap_marimo(
            NotebookView._create(
                self,
                self._indexes(selectors) if selectors else None,
                capture_state=capture_state,
            )
        )

    def render_html(
        self,
        *selectors: CellSelector,
        engine: EngineName = "embedded",
        network: Network = True,
        timeout: float | None = 30,
    ) -> str:
        """Evaluate the selected cells, or all cells, and return their HTML.

        The result holds the displayed elements as static markup, without the
        notebook's stylesheet. A cell that displays nothing adds nothing.
        """

        from ._execution import Evaluation

        indexes = self._indexes(selectors)
        with Evaluation(
            self, indexes, engine=engine, network=network, timeout=timeout
        ) as evaluation:
            evaluation.ready(timeout=timeout)
            parts = [
                evaluation.read(Selection(self._cells[index]), "html", timeout=timeout)
                for index in indexes
            ]
        return "\n".join(part for part in parts if part)

    def render_png(
        self,
        *selectors: CellSelector,
        scale: float = 1.0,
        network: Network = True,
        timeout: float | None = 30,
    ) -> bytes:
        """Evaluate the selected cells, or all cells, and return a PNG image.

        Needs the ``chromium`` extra. ``scale`` is the number of image pixels per
        CSS pixel, so ``scale=2`` doubles both dimensions and keeps the layout.
        """

        from ._execution import Evaluation

        if isinstance(scale, bool) or not isinstance(scale, int | float):
            raise TypeError("scale must be a positive finite number")
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError("scale must be a positive finite number")
        with Evaluation(
            self,
            self._indexes(selectors),
            engine="chromium",
            scale=scale,
            network=network,
            timeout=timeout,
        ) as evaluation:
            evaluation.ready(timeout=timeout)
            return evaluation.screenshot(timeout=timeout)

    def with_variables(
        self, values: Mapping[str, object] | None = None, /, **named: object
    ) -> Notebook:
        """Return an independent notebook with these variables added."""

        self._controller._require_open()
        notebook = Notebook._from_model(
            self._model,
            variables={**self._controller.variables, **(values or {}), **named},
            show_pinned_source=self._controller._options["show_source"],
        )
        notebook._source_document = self._source_document
        if not self._controller._source:
            notebook.theme = self._controller.theme
        return notebook

    def to_html(self) -> str:
        """Return the notebook definition as Notebook Kit HTML.

        ``from_html`` reads it back. Variables, attachments, and supplied imports
        stay in Python.
        """

        if self._model.lost_modes:
            self._controller._require_open()
            try:
                modes = [cell.mode for cell in self.cells]
            except ImportError:
                # The stored source records the lost languages, which any later
                # analysis of it restores.
                return self._controller.to_html()
            return self._model.with_modes(modes).to_html()
        return self._controller.to_html()

    def close(self) -> None:
        """Close every view and engine of this notebook."""

        self._controller.close()
        if self._session is not None:
            self._session.close()

    def __enter__(self) -> Self:
        self._controller._require_open()
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def _display_(self) -> object:
        # marimo prefers this hook, which gives each output its own UI element.
        return self.view()

    def _repr_mimebundle_(self, **kwargs: Any) -> Any:
        return self.view()._repr_mimebundle_(**kwargs)

    def __repr__(self) -> str:
        return f"Notebook({self.title!r}, cells={len(self._cells)})"

    def _analyze(self) -> NotebookAnalysis:
        self._controller._require_open()
        if self._analysis_cache is None:
            from ._analyzer import analyze

            self._analysis_cache = analyze(self)
        return self._analysis_cache

    async def _analyze_async(self) -> NotebookAnalysis:
        self._controller._require_open()
        if self._analysis_cache is None:
            from ._analyzer import analyze_async

            self._analysis_cache = await analyze_async(self)
        return self._analysis_cache

    def _pool(self, engine: EngineName, network: Network) -> EvaluationPool:
        if engine not in {"embedded", "chromium"}:
            raise ValueError("engine must be embedded or chromium")
        key = engine, validate_network(network)
        return self._pools.setdefault(key, EvaluationPool(self, *key))

    def _widget_session(self) -> _NotebookSession:
        self._controller._require_open()
        if self._session is None:
            from ._widget_session import _NotebookSession

            self._session = _NotebookSession(self._controller, self._model)
        return self._session

    def _indexes(self, selectors: Sequence[CellSelector]) -> tuple[int, ...]:
        """Return the selected positions in notebook order, or every position."""

        if not selectors:
            return tuple(range(len(self._cells)))
        indexes: list[int] = []
        for selector in selectors:
            index = self._cell(selector).index
            if index in indexes:
                raise ValueError("cell selectors must identify distinct cells")
            indexes.append(index)
        return tuple(sorted(indexes))

    def _cell(self, selector: CellSelector) -> NotebookCell:
        if isinstance(selector, NotebookCell):
            if selector._owner is not self:
                raise ValueError("NotebookCell belongs to another Notebook")
            return selector
        if isinstance(selector, Cell):
            if selector.key is None:
                raise ValueError("authored cell selectors require a key")
            return self._cells[selector.key]
        if isinstance(selector, str):
            return self._cells[selector]
        raise TypeError(
            "cell selector must be a key, Cell, or NotebookCell. Pass several cells as "
            "separate arguments"
        )
