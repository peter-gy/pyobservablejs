"""Sources of the notebooks that a notebook imports."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from ._host import Network
from ._observable_fetch import (
    DOCUMENT_API_HOST,
    fetch_observablehq_document,
    notebook_reference,
    observablehq_url,
)
from ._observable_model import notebook_model_from_observablehq_document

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
    nested: dict[str, NotebookModel] = {}
    models: dict[str, NotebookModel] = {}
    for specifier, notebook in imports.items():
        if not isinstance(specifier, str) or not specifier:
            raise TypeError("imports keys must be notebook specifiers")
        if not isinstance(notebook, Notebook):
            raise TypeError(f"imports[{specifier!r}] must be a Notebook")
        nested.update(notebook._model.imports)
        models[notebook_reference(specifier)] = notebook._model
    return {**nested, **models}


def load_import(
    model: NotebookModel,
    specifier: str,
    *,
    network: Network = True,
    timeout: float | None = 30,
) -> dict[str, Any]:
    """Return one imported notebook as a runtime source record."""

    reference = notebook_reference(specifier)
    # Observable documents pin their imports, so a pinned reference also answers
    # to the specifier that the cell uses.
    names = [
        reference,
        *(name for name, pinned in model.resolutions.items() if pinned == reference),
        _REVISION.sub("", reference),
    ]
    for name in names:
        if name in model.imports:
            return _source(model.imports[name])
    if network is not True and (not network or DOCUMENT_API_HOST not in network):
        raise PermissionError(
            f"The notebook imports {specifier!r}. Pass it in imports= or allow "
            f"{DOCUMENT_API_HOST} in network="
        )
    document = fetch_observablehq_document(reference, timeout=timeout)
    return {
        **_source(notebook_model_from_observablehq_document(document)),
        "baseUrl": observablehq_url(reference),
    }


def _source(model: NotebookModel) -> dict[str, Any]:
    return {"source": model.to_html(), "attachments": dict(model.attachments)}


class ImportChannel:
    """Answers source requests from the views of one widget session."""

    def __init__(self, session: Any, model: NotebookModel) -> None:
        self._session = session
        self._model = model
        self._closed = False
        self._sources: dict[str, asyncio.Task[dict[str, Any]]] = {}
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
            specifier = content.get("specifier")
            if not isinstance(specifier, str):
                raise TypeError("Notebook import specifier must be a string")
            self._requests[request_id] = asyncio.get_running_loop().create_task(
                self._respond(request_id, specifier)
            )
        except (ValueError, TypeError, RuntimeError) as error:
            self._fail(request_id, error)

    async def _respond(self, request_id: str, specifier: str) -> None:
        try:
            task = self._sources.get(specifier)
            if task is None:
                task = asyncio.create_task(
                    asyncio.to_thread(load_import, self._model, specifier)
                )
                self._sources[specifier] = task
                task.add_done_callback(
                    lambda completed: self._source_finished(specifier, completed)
                )
            self._send(request_id, result=await asyncio.shield(task))
        except asyncio.CancelledError:
            pass
        except (OSError, ValueError, TypeError, LookupError, RuntimeError) as error:
            self._fail(request_id, error)
        finally:
            self._requests.pop(request_id, None)

    def _source_finished(
        self, specifier: str, task: asyncio.Task[dict[str, Any]]
    ) -> None:
        # Retrieve failures even when every requesting view has already closed.
        failed = task.cancelled() or task.exception() is not None
        if failed and self._sources.get(specifier) is task:
            del self._sources[specifier]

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
