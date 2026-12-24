"""Headless notebook evaluation in the embedded engine or Chromium."""

from __future__ import annotations

import asyncio
import threading
import weakref
from collections.abc import AsyncGenerator, Callable, Generator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Self

from . import errors
from ._analysis import decode_analysis
from ._data import Selection
from ._datasets import DatasetInfo, ReadFormat, decode_datasets, decode_read
from ._host import EmbeddedEngine, EngineHost, EngineName, EngineReply, Network
from ._imports import load_import
from ._readback import state_from_readback, validate_readback_wire
from .types import ViewState

if TYPE_CHECKING:
    from ._notebook import Notebook


@dataclass(frozen=True)
class _Snapshot:
    revision: int
    generation: str
    state: ViewState
    datasets: tuple[DatasetInfo, ...]
    diagnostics: tuple[errors.Diagnostic, ...]


class Evaluation:
    """One engine that evaluates a selection of cells and their dependencies.

    Every request first applies the notebook's current variables. Each accepted
    reply replaces the snapshot behind ``state``, ``datasets``, and
    ``diagnostics``.
    """

    _snapshot: _Snapshot

    def __init__(
        self,
        notebook: Notebook,
        indexes: tuple[int, ...],
        *,
        engine: EngineName = "embedded",
        scale: float = 1.0,
        network: Network = True,
        timeout: float | None = 30,
    ) -> None:
        controller = notebook._controller
        controller._require_open()
        self._notebook = notebook
        self._indexes = indexes
        self._engine: EngineName = engine
        self._network = network
        self._timeout = timeout
        self._identity = object()
        self._closed = False
        self._opened = False
        self._sync_lock = threading.Lock()
        self._snapshot_lock = threading.Lock()
        self._sequence = controller._variable_update_seq
        self._variable_wire = controller._variables
        self._spec = controller._spec
        self._host = _start_engine(engine, scale, network, self._load_import)
        self._finalizer = weakref.finalize(self, self._host.close)
        controller._resources.add(self)

    def open(self) -> Self:
        """Prepare the engine after its owner has acquired the closeable resource."""

        with self._sync_lock:
            if self._closed:
                raise errors.ViewClosedError("Notebook execution is closed")
            if self._opened:
                return self
            controller = self._notebook._controller
            try:
                controller._require_open()
                if self._spec is not controller._spec:
                    raise errors.StaleViewError("Notebook definition changed")
                self._sequence = controller._variable_update_seq
                self._variable_wire = controller._variables
                self._accept(
                    self._request(
                        "open",
                        timeout=self._timeout,
                        source=controller._source or controller._spec,
                        options={
                            "keys": controller._cell_keys,
                            "selection": self._indexes,
                            "variables": self._variable_wire,
                            "attachments": controller._attachments,
                        },
                    )
                )
                self._opened = True
                return self
            except BaseException:
                self.close()
                raise

    @property
    def state(self) -> ViewState:
        return self._snapshot.state

    @property
    def datasets(self) -> tuple[DatasetInfo, ...]:
        return self._snapshot.datasets

    @property
    def diagnostics(self) -> tuple[errors.Diagnostic, ...]:
        return self._snapshot.diagnostics

    def ready(self, *, timeout: float | None = 30) -> ViewState:
        """Wait for current evaluation to settle; raise structured notebook errors."""

        self._accept(self._request("ready", timeout=timeout))
        if self.diagnostics:
            raise errors._exception_for(self.diagnostics)
        if not self.state.settled:
            raise errors.StaleViewError(
                "Notebook changed after the readiness checkpoint"
            )
        return self.state

    def discover(self, *, timeout: float | None = 30) -> None:
        self._accept(
            self._request("discover", timeout=timeout, deadline=_deadline(timeout))
        )

    async def discover_async(self, *, timeout: float | None = 30) -> None:
        async with self._async_transport_guard():
            await asyncio.to_thread(self._sync_variables, timeout)
            reply = await self._host.request_async(
                "discover", timeout=timeout, deadline=_deadline(timeout)
            )
            self._accept(reply)

    def read(
        self, selection: Selection, format: ReadFormat, *, timeout: float | None = 30
    ) -> Any:
        return self._decode(self._select("read", selection, format, timeout))

    async def read_async(
        self, selection: Selection, format: ReadFormat, *, timeout: float | None = 30
    ) -> Any:
        return self._decode(
            await self._select_async("read", selection, format, timeout)
        )

    def describe(self, selection: Selection, *, timeout: float | None = 30) -> object:
        return self._select("describe", selection, "python", timeout).message["result"]

    async def describe_async(
        self, selection: Selection, *, timeout: float | None = 30
    ) -> object:
        reply = await self._select_async("describe", selection, "python", timeout)
        return reply.message["result"]

    def screenshot(self, *, timeout: float | None = 30) -> bytes:
        """Capture the rendered notebook as PNG in Chromium."""

        reply = self._request("screenshot", timeout=timeout)
        self._check_reply(reply)
        return self._decode(reply)

    def _select(
        self,
        operation: str,
        selection: Selection,
        format: ReadFormat,
        timeout: float | None,
    ) -> EngineReply:
        parameters = self._parameters(selection, format, timeout)
        with self._transport_guard():
            reply = self._host.request(operation, timeout=timeout, **parameters)
            self._check_reply(reply)
            return reply

    async def _select_async(
        self,
        operation: str,
        selection: Selection,
        format: ReadFormat,
        timeout: float | None,
    ) -> EngineReply:
        async with self._async_transport_guard():
            parameters = await asyncio.to_thread(
                self._parameters, selection, format, timeout
            )
            reply = await self._host.request_async(
                operation, timeout=timeout, **parameters
            )
            self._check_reply(reply)
            return reply

    def _parameters(
        self, selection: Selection, format: ReadFormat, timeout: float | None
    ) -> dict[str, object]:
        # A variable replacement starts a new generation, so the selection is
        # checked against the generation that follows it.
        self._sync_variables(timeout)
        return selection.request(
            self._notebook, self._identity, self._snapshot.generation, format
        )

    def _decode(self, reply: EngineReply) -> Any:
        with self._transport_guard():
            return decode_read(reply.message["result"], self._notebook, reply.buffers)

    def _request(self, operation: str, **params: Any) -> EngineReply:
        with self._transport_guard():
            if operation != "open":
                self._sync_variables(params.get("timeout", self._timeout))
            return self._host.request(operation, **params)

    def _sync_variables(self, timeout: float | None) -> None:
        with self._transport_guard(), self._sync_lock:
            controller = self._notebook._controller
            controller._require_open()
            if self._spec is not controller._spec:
                raise errors.StaleViewError("Notebook definition changed")
            sequence = controller._variable_update_seq
            wire = controller._variables
            if sequence == self._sequence and wire is self._variable_wire:
                return
            update = controller._variable_update
            if sequence == self._sequence + 1 and update.get("kind") == "set":
                operation, values = "update", update["values"]
            else:
                operation, values = "replace", wire
            self._accept(
                self._host.request(operation, timeout=timeout, variables=values)
            )
            self._sequence, self._variable_wire = sequence, wire

    @contextmanager
    def _transport_guard(self) -> Generator[None]:
        try:
            yield
        except (
            errors.NotebookTimeoutError,
            errors.ProtocolError,
            errors.ViewClosedError,
        ):
            self.close()
            raise

    @asynccontextmanager
    async def _async_transport_guard(self) -> AsyncGenerator[None]:
        try:
            yield
        except (
            asyncio.CancelledError,
            errors.NotebookTimeoutError,
            errors.ProtocolError,
            errors.ViewClosedError,
        ):
            await asyncio.to_thread(self.close)
            raise

    def _accept(self, reply: EngineReply) -> None:
        with self._transport_guard():
            self._check_reply(reply)
            self._accept_snapshot(reply.message["result"])

    def _check_reply(self, reply: EngineReply) -> None:
        if "error" in reply.message:
            if "snapshot" in reply.message:
                self._accept_snapshot(reply.message["snapshot"])
            raise errors._exception_for(
                tuple(
                    errors._diagnostic_from_wire(item)
                    for item in reply.message["error"]
                )
            )
        if "result" not in reply.message:
            raise errors.ProtocolError("Notebook response has no result")

    def _accept_snapshot(self, value: Any) -> None:
        required = {"generation", "state", "datasets", "diagnostics"}
        if (
            not isinstance(value, dict)
            or not required <= set(value)
            or set(value) - required - {"inspection"}
            or not isinstance(value["generation"], str)
        ):
            raise errors.ProtocolError("Invalid server snapshot")
        notebook = self._notebook
        if "inspection" in value and notebook._analysis_cache is None:
            notebook._analysis_cache = decode_analysis(value["inspection"], notebook)
        snapshot = _Snapshot(
            value["state"]["revision"],
            value["generation"],
            state_from_readback(
                notebook,
                self._indexes,
                validate_readback_wire(value["state"], self._indexes),
            ),
            decode_datasets(
                value["datasets"], notebook, value["generation"], self._identity
            ),
            tuple(errors._diagnostic_from_wire(item) for item in value["diagnostics"]),
        )
        with self._snapshot_lock:
            previous = getattr(self, "_snapshot", None)
            if previous is None or snapshot.revision > previous.revision:
                self._snapshot = snapshot

    def _load_import(self, specifier: str) -> dict[str, Any]:
        return load_import(
            self._notebook._model,
            specifier,
            network=self._network,
            timeout=self._timeout,
        )

    def close(self) -> None:
        """Stop the engine and release all pending reads and reactive resources."""

        if self._closed:
            return
        self._closed = True
        self._notebook._controller._resources.discard(self)
        self._finalizer()

    def __enter__(self) -> Self:
        return self.open()

    def __exit__(self, *_exc: object) -> None:
        self.close()


def _deadline(timeout: float | None) -> float | None:
    """Return when discovery reports partial results, before the request times out."""

    return None if timeout is None else timeout * 900


def _start_engine(
    engine: EngineName,
    scale: float,
    network: Network,
    source: Callable[[str], dict[str, Any]],
) -> EngineHost:
    if engine == "chromium":
        from ._chromium import ChromiumEngine

        return ChromiumEngine(scale=scale, network=network, source=source)
    if engine == "embedded":
        return EmbeddedEngine(network=network, source=source)
    raise ValueError("engine must be embedded or chromium")
