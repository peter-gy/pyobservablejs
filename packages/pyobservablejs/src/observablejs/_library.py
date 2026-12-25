"""The TypeScript library that reads notebook sources.

Python passes a source through unchanged and decodes what the library finds in it.
The library runs in the embedded engine. Pyodide runs it in the JavaScript engine
that hosts Python.
"""

from __future__ import annotations

import functools
import importlib
import json
import pathlib
import sys
import threading
from collections.abc import Callable, Mapping
from typing import Any

from . import errors
from ._host import EmbeddedEngine
from ._inspection import NotebookInspection, decode_inspection

# Notebook Kit HTML, a specification with cells, or an ObservableHQ document
# under the key "document".
NotebookSource = str | Mapping[str, Any]


def inspect_source(
    source: NotebookSource, attachments: Mapping[str, object]
) -> NotebookInspection:
    """Return the cells of a source and their analysis, without evaluating a cell."""

    return decode_inspection(
        _request("inspect", source=source, options={"attachments": attachments})
    )


def notebook_html(source: NotebookSource) -> str:
    """Return a source as Notebook Kit HTML."""

    return _request("html", source=source)


def _request(operation: str, **params: Any) -> Any:
    if sys.platform == "emscripten":
        message = {"operation": operation, **params}
        reply = json.loads(_pyodide_library()(json.dumps(message)))
    else:
        engine = _shared.acquire()
        try:
            reply = engine.request(operation, **params).message
        finally:
            _shared.release()
    if "error" in reply:
        failure = errors._diagnostic_from_wire(reply["error"][0])
        raise ValueError(f"Unable to read the notebook: {failure.message}")
    return reply["result"]


@functools.cache
def _pyodide_library() -> Callable[[str], str]:
    # Only Pyodide has this module, which no type checker finds.
    run_js = importlib.import_module("pyodide.code").run_js

    script = pathlib.Path(__file__).parent / "static" / "definition.js"
    code = script.read_text(encoding="utf-8")
    return run_js(f"(() => {{ {code}\nreturn observablejs.answer; }})()")


class _SharedEngine:
    """One offline engine for all notebooks, closed after ``_IDLE`` seconds without a lease."""

    _IDLE = 30.0

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._engine: EmbeddedEngine | None = None
        self._leases = 0
        self._timer: threading.Timer | None = None

    def acquire(self) -> EmbeddedEngine:
        with self._lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            # A timeout closes the engine.
            if self._engine is None or self._engine.closed:
                self._engine = EmbeddedEngine(network=False)
            self._leases += 1
            return self._engine

    def release(self) -> None:
        with self._lock:
            self._leases -= 1
            engine = self._engine
            if self._leases or engine is None or engine.closed:
                return
            self._timer = threading.Timer(self._IDLE, self._expire, (engine,))
            self._timer.daemon = True
            self._timer.start()

    def _expire(self, engine: EmbeddedEngine) -> None:
        with self._lock:
            # A lease taken after the timer fired keeps the engine.
            if self._leases or self._engine is not engine:
                return
            self._engine = None
        engine.close()


_shared = _SharedEngine()
