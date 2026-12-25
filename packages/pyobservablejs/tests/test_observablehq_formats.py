from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, cast

import observablejs as obs
import pytest


@pytest.mark.parametrize("stdlib,profile", [("1", "observable"), ("2", "notebook-kit")])
def test_native_document_languages_are_independent_of_library(
    stdlib: Literal["1", "2"], profile: str
):
    document: obs.types.ObservableDocument = {
        "body": {
            "stdlib": stdlib,
            "cells": [
                {"id": 0, "mode": "js", "value": "const x = 1;"},
                {"id": 1, "mode": "ojs", "value": "y = 2"},
                {"id": 2, "mode": "ts", "value": "const z: number = 3;"},
            ],
            "files": [
                {
                    "name": "data.csv",
                    "href": "https://example.test/data.csv",
                    "type": "text/csv",
                    "lastModified": 12.75,
                    "size": 12,
                }
            ],
        }
    }
    notebook = obs.Notebook.from_observablehq_document(document)
    restored = obs.Notebook.from_html(notebook.to_html())
    try:
        assert [cell.mode for cell in notebook.cells] == ["js", "ojs", "ts"]
        assert [cell.mode for cell in restored.cells] == ["js", "ojs", "ts"]
        assert len({cell.id for cell in notebook.cells}) == 3
        assert notebook.cells.keys() == ("cell-3", "cell-1", "cell-2")
        assert restored.cells.keys() == notebook.cells.keys()
        assert notebook.cells["cell-3"] is notebook.cells[0]
        assert notebook.runtime_profile == profile
        assert restored.runtime_profile == profile
        assert (
            notebook.state.files["data.csv"]["url"] == "https://example.test/data.csv"
        )
        assert notebook.state.files["data.csv"]["lastModified"] == 12
    finally:
        restored.close()
        notebook.close()


def _lossy_document(
    *nodes: dict[str, object], modes: tuple[str, ...]
) -> obs.types.ObservableDocument:
    return cast(
        obs.types.ObservableDocument,
        {
            "nodes": [
                {"id": index, "mode": "js", **node}
                for index, node in enumerate(nodes, start=1)
            ],
            "resolutions": [
                {"type": "stdlib", "specifier": "stdlib", "value": "2"},
                *(
                    {"type": "unsupported_mode", "specifier": mode, "value": "js"}
                    for mode in modes
                ),
            ],
        },
    )


def test_lost_cell_languages_are_restored_from_syntax():
    document = _lossy_document(
        {"value": "const answer = 42;"},
        {"value": "const text: string = `${answer}`;"},
        {"value": "viewof gain = Inputs.range()"},
        {"value": "display(<b>{answer}</b>)"},
        {"value": "digraph { a -> b }"},
        {"value": "function double(x) { return x * 2; }"},
        {"value": "# Title", "mode": "md"},
        modes=("mjs", "ts", "tsx", "dot"),
    )
    expected = ["js", "ts", "ojs", "tsx", "dot", "js", "md"]
    with (
        obs.Notebook.from_observablehq_document(document) as notebook,
        obs.Notebook.from_html(notebook.to_html()) as restored,
    ):
        assert [cell.mode for cell in notebook.cells] == expected
        assert notebook.cells[1].references == ("answer",)
        assert [cell.mode for cell in restored.cells] == expected
        assert notebook.data["answer"].to_python() == 42


def test_agent_conversations_are_not_cells():
    document = _lossy_document(
        {"value": "Chart the sales", "data": {"agent": False, "attachments": []}},
        {"value": "The data starts in 2020.", "data": {"agent": True}},
        {"value": "const sales = [1, 2];", "data": {"agent": True, "tool": {}}},
        {"value": "const total = 3;", "data": {"agent": True}},
        {"value": "Plot.plot({marks: []})", "data": {"agent": True}},
        {"value": "chart = 5", "data": {"agent": True}},
        {"value": "// Draw the chart\ndisplay(total)", "data": {"agent": True}},
        modes=("chat", "mjs", "think", "tool"),
    )
    with obs.Notebook.from_observablehq_document(document) as notebook:
        assert [cell.id for cell in notebook.cells] == [3, 4, 5, 6, 7]
        assert notebook.source_document is not None
        nodes = notebook.source_document["nodes"]
        assert isinstance(nodes, Sequence)
        assert len(nodes) == 7


@pytest.mark.usefixtures("without_engine")
def test_documents_round_trip_where_nothing_can_analyze_them():
    document = _lossy_document({"value": "const answer = 42;"}, modes=("mjs",))
    chat = _lossy_document({"value": "answer = 42"}, modes=("chat", "think"))
    with (
        obs.Notebook.from_observablehq_document(document) as notebook,
        obs.Notebook.from_html(notebook.to_html()) as restored,
        obs.Notebook.from_observablehq_document(chat) as conversation,
    ):
        assert restored.to_html() == notebook.to_html()
        assert conversation.cells[0].mode == "ojs"


def test_document_resolutions_select_the_library_and_theme():
    with obs.Notebook.from_observablehq_document(
        {
            "nodes": [{"id": 1, "mode": "md", "value": "# Title"}],
            "resolutions": [
                {
                    "type": "stdlib",
                    "specifier": "theme",
                    "value": "light-dark(air, ink)",
                },
                {"type": "stdlib", "specifier": "stdlib", "value": "2"},
            ],
        }
    ) as notebook:
        assert notebook.runtime_profile == "notebook-kit"
        assert notebook.theme == {"light": "air", "dark": "ink"}


def test_repeated_cell_names_keep_every_cell_addressable():
    with obs.Notebook.from_observablehq_document(
        {
            "nodes": [
                {"id": 1, "mode": "md", "name": "note", "value": "First"},
                {"id": 2, "mode": "md", "name": "note", "value": "Second"},
            ]
        }
    ) as notebook:
        assert notebook.cells.keys() == ("note", "cell-2")
        assert [cell.output for cell in notebook.cells] == ["note", "note"]


@pytest.mark.parametrize(
    ("document", "message"),
    [
        (
            {
                "cells": [{"id": 0, "mode": "js", "value": "const x = 1;"}],
                "files": [{}],
            },
            "file name must be a nonempty string",
        ),
        (
            {
                "nodes": [],
                "resolutions": [{"type": "notebook", "specifier": "@example/value"}],
            },
            "resolution type, specifier, and value must be strings",
        ),
        (
            {"cells": [{"id": 0, "mode": "js", "value": 1}]},
            "cell value must be a string",
        ),
    ],
)
def test_observable_document_records_are_validated(document, message: str):
    with pytest.raises(TypeError, match=message):
        obs.Notebook.from_observablehq_document(document)
