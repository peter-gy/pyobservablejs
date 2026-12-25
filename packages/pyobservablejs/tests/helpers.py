from __future__ import annotations

import asyncio
import base64
import urllib.parse
from collections.abc import Callable
from typing import Any

import observablejs as obs
import pytest

ObservableHQResponseInstaller = Callable[
    [dict[str, Any]], list[tuple[str, float | None]]
]
ScriptTags = Callable[[str], list[dict[str, Any]]]
DocumentTitle = Callable[[str], str]
BrowserValueSync = Callable[..., None]
CommentNodes = Callable[[str], list[str]]


def notebook_session(notebook: obs.Notebook) -> Any:
    """Return the private widget model used for browser protocol assertions."""

    return notebook._session or notebook._widget_session()


def wire_variables(notebook: obs.Notebook) -> dict[str, Any]:
    """Return the serialized variables that the browser receives."""

    session = notebook_session(notebook)
    state = session.get_state()
    return {name: state[f"_variable:{name}"] for name in state["_variable_names"]}


def wire_update(notebook: obs.Notebook) -> dict[str, Any]:
    """Return the latest variable change with the values that it names."""

    session = notebook_session(notebook)
    update = dict(session.get_state()["_variable_update"])
    if update:
        variables = wire_variables(notebook)
        update["values"] = {name: variables[name] for name in update.pop("names")}
    return update


def readback_state(
    snapshot: dict[str, Any], *, publisher: str = "tab"
) -> dict[str, Any]:
    """Return the browser message that carries every cell of a complete readback."""

    version = snapshot["revision"]
    results = snapshot["results"]
    source = {"publisher": publisher, "version": version}
    return {
        "_readback": {
            **snapshot,
            "publisher": publisher,
            "results": dict.fromkeys(results, version),
        },
        **{
            f"_result_{index}": {**source, **result}
            for index, result in results.items()
        },
    }


def line_indent(source: str, text: str) -> int:
    matches = [line for line in source.splitlines() if line.strip() == text]
    assert len(matches) == 1
    return len(matches[0]) - len(matches[0].lstrip(" "))


def decode_data_url(url: str) -> tuple[str, bytes]:
    header, data = url.split(",", 1)
    assert header.startswith("data:"), url
    metadata = header.removeprefix("data:").split(";")
    mime_type = metadata[0]
    payload = (
        base64.b64decode(data)
        if "base64" in metadata
        else urllib.parse.unquote_to_bytes(data)
    )
    return mime_type, payload


class Browser:
    def __init__(self, view: obs.NotebookView, monkeypatch: pytest.MonkeyPatch):
        self.view = view
        self.messages: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        monkeypatch.setattr(view, "send", self.send)

    def send(self, content: dict[str, Any], buffers: object = None) -> None:
        self.messages.put_nowait(content)

    def deliver(self, *, buffers: tuple[bytes, ...] = (), **content: object) -> None:
        self.view._handle_custom_msg(
            {"kind": "observablejs:access", "protocol": 1, **content},
            list(buffers),
        )

    def ready(self, generation: str = "first") -> None:
        self.view.set_trait("_generation", generation)

    def catalog(self, values: object, generation: str = "first") -> None:
        self.view.set_trait("_datasets", {"generation": generation, "values": values})

    async def message(self) -> dict[str, Any]:
        return await asyncio.wait_for(self.messages.get(), 1)

    def reply(
        self,
        request: dict[str, Any],
        result: object,
        *,
        buffers: tuple[bytes, ...] = (),
    ) -> None:
        self.deliver(
            type="response",
            id=request["id"],
            generation=request["generation"],
            result=result,
            buffers=buffers,
        )
