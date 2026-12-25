from __future__ import annotations

import asyncio
import threading
from typing import Any, cast

import observablejs as obs
import pytest
from helpers import notebook_session


def test_import_requests_share_source_and_cancel_independently(monkeypatch):
    async def run():
        started = asyncio.Event()
        release = threading.Event()
        loop = asyncio.get_running_loop()
        fetched: list[str] = []

        def fetch(specifier: str, **_options: Any):
            fetched.append(specifier)
            loop.call_soon_threadsafe(started.set)
            assert release.wait(5)
            return {
                "id": "0123456789abcdef",
                "version": 3,
                "body": {
                    "stdlib": "2",
                    "cells": [
                        {"id": 0, "mode": "ts", "value": "const answer: number = 42;"}
                    ],
                },
            }

        monkeypatch.setattr("observablejs._imports.fetch_observablehq_document", fetch)
        notebook = obs.Notebook()
        session = notebook_session(notebook)
        replies: list[dict[str, Any]] = []
        received = asyncio.Event()

        def send(message, **_options):
            replies.append(message)
            received.set()

        monkeypatch.setattr(session, "send", send)
        envelope = {"kind": "observablejs:import", "protocol": 1}
        try:
            for request_id in ("cancelled", "active"):
                session._handle_custom_msg(
                    {
                        **envelope,
                        "type": "request",
                        "id": request_id,
                        "specifier": "@example/source",
                        "requested": "@example/source",
                    },
                    [],
                )
            await asyncio.wait_for(started.wait(), 5)
            session._handle_custom_msg(
                {**envelope, "type": "cancel", "id": "cancelled"}, []
            )
            release.set()
            await asyncio.wait_for(received.wait(), 5)
            assert fetched == ["@example/source"]
            assert [reply["id"] for reply in replies] == ["active"]
            document = replies[0]["result"]["source"]["document"]
            assert document["body"]["cells"][0]["mode"] == "ts"
        finally:
            release.set()
            notebook.close()

    asyncio.run(run())


def test_failed_imports_are_reported_and_can_be_retried(monkeypatch):
    async def run():
        attempts = 0

        def fetch(_specifier, **_options):
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise OSError("source unavailable")
            return {"cells": [{"id": 1, "mode": "js", "value": "const x = 1;"}]}

        monkeypatch.setattr("observablejs._imports.fetch_observablehq_document", fetch)
        notebook = obs.Notebook()
        session = notebook_session(notebook)
        replies: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        monkeypatch.setattr(session, "send", replies.put_nowait)
        try:
            results = []
            for request_id in ("failed", "retry"):
                session._handle_custom_msg(
                    {
                        "kind": "observablejs:import",
                        "protocol": 1,
                        "type": "request",
                        "id": request_id,
                        "specifier": "@example/source",
                        "requested": "@example/source",
                    },
                    [],
                )
                results.append(await asyncio.wait_for(replies.get(), 5))
            assert attempts == 2
            assert results[0]["error"] == {
                "name": "OSError",
                "message": "source unavailable",
            }
            assert results[1]["id"] == "retry"
            cells = results[1]["result"]["source"]["document"]["cells"]
            assert cells[0]["value"] == "const x = 1;"
        finally:
            notebook.close()

    asyncio.run(run())


def test_views_receive_supplied_imports_without_a_fetch(monkeypatch):
    def fetch(specifier: str, **_options: Any):
        raise AssertionError(f"fetched {specifier}")

    monkeypatch.setattr("observablejs._imports.fetch_observablehq_document", fetch)
    base = obs.Notebook(
        obs.js("const rate = 0.2;", key="rate"),
        files={"rates.csv": "https://example.test/rates.csv"},
    )
    middle = obs.Notebook(
        obs.js('import {rate} from "observable:@me/base";', key="middle"),
        imports={"@me/base": base},
    )
    notebook = obs.Notebook(
        obs.js('import {rate} from "observable:@me/middle";', key="main"),
        imports={"observable:@me/middle": middle},
    )

    async def run():
        session = notebook_session(notebook)
        replies: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        monkeypatch.setattr(session, "send", replies.put_nowait)
        for index, specifier in enumerate(("@me/middle", "@me/base@12")):
            session._handle_custom_msg(
                {
                    "kind": "observablejs:import",
                    "protocol": 1,
                    "type": "request",
                    "id": str(index),
                    "specifier": specifier,
                    "requested": specifier,
                },
                [],
            )
        results = {}
        for _ in range(2):
            reply = await asyncio.wait_for(replies.get(), 5)
            results[reply["id"]] = reply["result"]
        assert results["0"] == {"source": middle._model.source, "attachments": {}}
        assert results["1"]["source"] == base._model.source
        assert results["1"]["attachments"]["rates.csv"]["url"] == (
            "https://example.test/rates.csv"
        )

    try:
        asyncio.run(run())
    finally:
        for item in (notebook, middle, base):
            item.close()


def test_imports_require_notebooks():
    with pytest.raises(TypeError, match="must be a Notebook"):
        obs.Notebook(imports=cast(Any, {"@me/base": "<notebook></notebook>"}))
    with pytest.raises(TypeError, match="imports must map"):
        obs.Notebook(imports=cast(Any, [obs.Notebook()]))
