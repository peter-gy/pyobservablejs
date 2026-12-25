"""Sources of the notebooks that a notebook imports."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any, cast

from ._host import Network, network_allows
from ._observable_fetch import (
    DOCUMENT_API_HOST,
    fetch_observablehq_document,
    notebook_reference,
)

if TYPE_CHECKING:
    from ._model import NotebookModel
    from ._notebook import Notebook

_REVISION = re.compile(r"(?:@(?:\d+|latest)|~\d+)$")


def import_models(
    imports: Mapping[str, Notebook] | None,
) -> dict[str, NotebookModel]:
    """Return supplied notebooks by reference, with the notebooks they import."""

    from ._notebook import Notebook

    if imports is None:
        return {}
    if not isinstance(imports, Mapping):
        raise TypeError("imports must map notebook specifiers to Notebook objects")
    models: dict[str, NotebookModel] = {}
    for specifier, notebook in imports.items():
        if not isinstance(specifier, str) or not specifier:
            raise TypeError("imports keys must be notebook specifiers")
        if not isinstance(notebook, Notebook):
            raise TypeError(f"imports[{specifier!r}] must be a Notebook")
        models[notebook_reference(specifier)] = notebook._model
    nested: dict[str, NotebookModel] = {}
    for model in models.values():
        for reference, dependency in model.imports.items():
            if reference in models:
                continue
            if nested.setdefault(reference, dependency) is not dependency:
                raise ValueError(
                    f"The supplied notebooks import different notebooks as "
                    f"{reference!r}. Add the one to use to imports"
                )
    return {**nested, **models}


class NotebookImports:
    """Finds the notebooks that one evaluation or widget session imports."""

    def __init__(self, model: NotebookModel) -> None:
        self._models = model.imports

    def load(
        self,
        reference: str,
        requested: str,
        *,
        network: Network = True,
        timeout: float | None = 30,
    ) -> dict[str, Any]:
        """Return an imported notebook as the runtime reads it.

        A document can pin its import to the revision that ``reference`` names. A
        supplied notebook also answers to ``requested``, the name in the cell.
        """

        names = [notebook_reference(name) for name in (reference, requested)]
        for name in (*names, *(_REVISION.sub("", name) for name in names)):
            if name in self._models:
                model = self._models[name]
                return {"source": model.source, "attachments": dict(model.files)}
        if not network_allows(network, DOCUMENT_API_HOST):
            raise PermissionError(
                f"The notebook imports {requested!r}. Pass it in imports= or allow "
                f"{DOCUMENT_API_HOST} in network="
            )
        document = fetch_observablehq_document(names[0], timeout=timeout)
        return {"source": {"document": document}}


class ImportChannel:
    """Answers source requests from the views of one widget session."""

    def __init__(self, session: Any, model: NotebookModel) -> None:
        self._session = session
        self._imports = NotebookImports(model)
        self._closed = False
        self._sources: dict[tuple[str, str], asyncio.Task[dict[str, Any]]] = {}
        self._requests: dict[str, asyncio.Task[None]] = {}
        session.on_msg(self._on_message)

    def _on_message(self, _widget: object, content: object, _buffers: object) -> None:
        if (
            not isinstance(content, Mapping)
            or content.get("kind") != "observablejs:import"
        ):
            return
        request_id = content.get("id")
        if not isinstance(request_id, str) or not request_id or self._closed:
            return
        if content.get("type") == "cancel":
            task = self._requests.pop(request_id, None)
            if task is not None:
                task.cancel()
            return
        if content.get("type") != "request" or request_id in self._requests:
            return
        try:
            if type(content.get("protocol")) is not int or content.get("protocol") != 1:
                raise ValueError("Notebook import protocol must be 1")
            names = content.get("specifier"), content.get("requested")
            if not all(isinstance(name, str) for name in names):
                raise TypeError("Notebook import specifier must be a string")
            self._requests[request_id] = asyncio.get_running_loop().create_task(
                self._respond(request_id, cast(tuple[str, str], names))
            )
        except (ValueError, TypeError, RuntimeError) as error:
            self._fail(request_id, error)

    async def _respond(self, request_id: str, names: tuple[str, str]) -> None:
        try:
            task = self._sources.get(names)
            if task is None:
                task = asyncio.create_task(
                    asyncio.to_thread(self._imports.load, *names)
                )
                self._sources[names] = task
                task.add_done_callback(
                    lambda completed: self._source_finished(names, completed)
                )
            self._send(request_id, result=await asyncio.shield(task))
        except asyncio.CancelledError:
            pass
        except (OSError, ValueError, TypeError, LookupError, RuntimeError) as error:
            self._fail(request_id, error)
        finally:
            self._requests.pop(request_id, None)

    def _source_finished(
        self, names: tuple[str, str], task: asyncio.Task[dict[str, Any]]
    ) -> None:
        # Retrieve failures even when every requesting view has already closed.
        failed = task.cancelled() or task.exception() is not None
        if failed and self._sources.get(names) is task:
            del self._sources[names]

    def _fail(self, request_id: str, error: Exception) -> None:
        self._send(
            request_id, error={"name": type(error).__name__, "message": str(error)}
        )

    def _send(self, request_id: str, **payload: object) -> None:
        if not self._closed:
            self._session.send(
                {
                    "kind": "observablejs:import",
                    "protocol": 1,
                    "type": "response",
                    "id": request_id,
                    **payload,
                }
            )

    def close(self) -> None:
        self._closed = True
        self._session.on_msg(self._on_message, remove=True)
        for task in [*self._requests.values(), *self._sources.values()]:
            task.cancel()
        self._requests.clear()
        self._sources.clear()
