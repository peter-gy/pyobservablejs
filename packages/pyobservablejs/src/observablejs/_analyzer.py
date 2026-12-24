"""Static analysis through one offline engine shared by all notebooks."""

from __future__ import annotations

import asyncio
import threading
from typing import TYPE_CHECKING, Any

from . import errors
from ._analysis import NotebookAnalysis, decode_analysis
from ._host import EmbeddedEngine, EngineReply

if TYPE_CHECKING:
    from ._notebook import Notebook


def _refuse_source(specifier: str) -> dict[str, Any]:
    raise RuntimeError(f"Static analysis cannot fetch {specifier}")


class _SharedEngine:
    """Lease an engine that closes after ``_IDLE`` seconds without a lease.

    A timed-out or cancelled analysis closes it, and the next lease starts a
    fresh one.
    """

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
            if self._engine is None or self._engine.closed:
                self._engine = EmbeddedEngine(network=False, source=_refuse_source)
            self._leases += 1
            return self._engine

    def release(self, engine: EmbeddedEngine) -> None:
        with self._lock:
            self._leases -= 1
            if self._leases or self._engine is not engine or engine.closed:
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


def analyze(notebook: Notebook, *, timeout: float | None = 30) -> NotebookAnalysis:
    """Analyze the notebook source without evaluating a cell."""

    parameters = _parameters(notebook)
    engine = _shared.acquire()
    try:
        reply = engine.request("inspect", timeout=timeout, **parameters)
    finally:
        _shared.release(engine)
    return _result(reply, notebook)


async def analyze_async(
    notebook: Notebook, *, timeout: float | None = 30
) -> NotebookAnalysis:
    """Analyze without blocking the event loop. Cancellation closes the engine."""

    parameters = _parameters(notebook)
    engine = await asyncio.to_thread(_shared.acquire)
    try:
        reply = await engine.request_async("inspect", timeout=timeout, **parameters)
    finally:
        _shared.release(engine)
    return _result(reply, notebook)


def _parameters(notebook: Notebook) -> dict[str, Any]:
    controller = notebook._controller
    return {
        "source": controller._source or controller._spec,
        "options": {
            "keys": controller._cell_keys,
            "attachments": controller._attachments,
        },
    }


def _result(reply: EngineReply, notebook: Notebook) -> NotebookAnalysis:
    if "error" in reply.message:
        raise errors._exception_for(
            tuple(errors._diagnostic_from_wire(item) for item in reply.message["error"])
        )
    if "result" not in reply.message:
        raise errors.ProtocolError("Notebook analysis response has no result")
    return decode_analysis(reply.message["result"], notebook)
