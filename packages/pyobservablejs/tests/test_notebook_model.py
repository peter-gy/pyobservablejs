from __future__ import annotations

from typing import cast

import observablejs as obs
import pytest
from helpers import DocumentTitle, ScriptTags
from observablejs._model import (
    NotebookModel,
    NotebookNode,
    notebook_model_from_html,
)
from observablejs._observable_model import notebook_model_from_observablehq_document


def test_notebook_model_serializes_python_authored_nodes(
    script_tags: ScriptTags,
) -> None:
    node = NotebookNode(
        id=7,
        value="answer = 42",
        mode="ojs",
        key="answer",
        pinned=True,
        output="answer",
    )
    model = NotebookModel(title="Demo", theme="air", nodes=(node,))

    assert model.spec == {
        "title": "Demo",
        "theme": "air",
        "cells": [
            {
                "id": 7,
                "value": "answer = 42",
                "mode": "ojs",
                "key": "answer",
                "pinned": True,
                "output": "answer",
            }
        ],
    }
    [script] = script_tags(model.to_notebook_html())
    assert script["attrs"].get("id") == "7"
    assert script["attrs"].get("type") == "application/vnd.observable.javascript"
    assert script["attrs"].get("data-pyobservablejs-key") == "answer"
    assert "name" not in script["attrs"]
    assert script["text"].strip() == "answer = 42"


def test_notebook_model_rejects_name_identity_metadata() -> None:
    with pytest.raises(ValueError, match="use key for public identity"):
        NotebookNode.from_spec(
            {
                "id": 1,
                "value": "answer = 42",
                "mode": "ojs",
                "name": "answer",
            }
        )


def test_notebook_node_rejects_non_integer_id() -> None:
    with pytest.raises(TypeError, match="Notebook cell id must be an integer"):
        NotebookNode.from_spec({"id": True})


def test_html_model_preserves_source_and_exposes_cell_nodes() -> None:
    source = """<!doctype html>
<notebook theme="coffee">
  <script id="3" type="application/vnd.observable.javascript" name="answer">
    answer = 42
  </script>
</notebook>
"""

    model = notebook_model_from_html(
        source,
        files=None,
        base_path=None,
        embed_file_attachments=False,
        rewrite_imports=False,
    )

    assert model.source == source
    assert model.theme == "coffee"
    assert model.spec == {}
    assert [node.to_spec() for node in model.nodes] == [
        {
            "id": 3,
            "value": "answer = 42",
            "mode": "ojs",
        }
    ]


def test_html_cells_without_ids_match_notebook_kit() -> None:
    source = """<!doctype html>
<notebook>
  <script type="module">
    const first = "é 🌍";
  </script>
  <script id="2">const second = 2;</script>
  <script id="2">const third = 3;</script>
  <script id="-1">const fourth = 4;</script>
  <script id="4.9">const fifth = 5;</script>
  <script type="text/markdown">Repeated</script>
  <script type="text/markdown">Repeated</script>
</notebook>
"""

    with obs.Notebook.from_html(source) as notebook:
        ids = [cell.id for cell in notebook.cells]
        graph = notebook.graph.snapshot()

    # Notebook Kit parses the same source inside the engine.
    assert [cell.id for cell in graph.cells] == ids
    assert (ids[1], ids[4]) == (2, 4)
    assert ids[6] == ids[5] + 1


def test_html_cell_ids_survive_edits_to_other_cells() -> None:
    def ids(*cells: str) -> dict[str, int]:
        scripts = "".join(f"<script>{cell}</script>" for cell in cells)
        notebook = obs.Notebook.from_html(f"<notebook>{scripts}</notebook>")
        return {cell.source: cell.id for cell in notebook.cells}

    before = ids("const a = 1;", "const b = 2;")
    after = ids("const c = 3;", "const b = 2;", "const a = 1;")

    assert after.items() >= before.items()


@pytest.mark.parametrize(
    ("source_id", "expected_id"),
    [
        ("\ufeff2\ufeff", 2),
        ("0x10", 16),
        ("0b10", 2),
        ("0o10", 8),
        ("077", 77),
        ("1.9", 1),
        ("1e3", 1000),
        ("1_0", None),
        ("９", None),
        ("\u00859\u0085", None),
        ("+0x10", None),
        (".5", None),
        ("Infinity", None),
        ("1e309", None),
    ],
)
def test_html_model_matches_ecmascript_number_for_cell_ids(
    source_id: str,
    expected_id: int | None,
) -> None:
    def cell_id(attribute: str) -> int:
        model = notebook_model_from_html(
            f"<notebook><script{attribute}>first = 1</script></notebook>",
            files=None,
            base_path=None,
            embed_file_attachments=False,
            rewrite_imports=False,
        )
        return model.nodes[0].id

    declared = cell_id(f' id="{source_id}"')
    assert declared == (cell_id("") if expected_id is None else expected_id)


def test_html_model_rejects_ids_above_the_javascript_safe_range() -> None:
    source = "<notebook><script id='9007199254740992'>answer = 42</script></notebook>"

    with pytest.raises(ValueError, match="between 1 and 9007199254740991"):
        notebook_model_from_html(
            source,
            files=None,
            base_path=None,
            embed_file_attachments=False,
            rewrite_imports=False,
        )


def test_observablehq_document_assigns_unused_ids_to_invalid_inputs() -> None:
    document = {
        "nodes": [
            {"mode": "md", "value": "first"},
            {"id": 1, "mode": "md", "value": "second"},
            {"id": 0, "mode": "md", "value": "third"},
            {"id": "-2", "mode": "md", "value": "fourth"},
            {"id": "missing", "mode": "md", "value": "fifth"},
        ]
    }

    model = notebook_model_from_observablehq_document(
        cast(obs.types.ObservableDocument, document)
    )

    assert [node.id for node in model.nodes] == [2, 1, 3, 4, 5]


@pytest.mark.parametrize("cell_id", ["1_0", "９", "\u00859\u0085", "1.5", "1e2"])
def test_observablehq_document_falls_back_for_non_ascii_integer_ids(
    cell_id: str,
) -> None:
    document = {
        "nodes": [
            {"id": cell_id, "mode": "md", "value": "fallback"},
            {"id": 2, "mode": "md", "value": "explicit"},
        ]
    }

    model = notebook_model_from_observablehq_document(
        cast(obs.types.ObservableDocument, document)
    )

    assert [node.id for node in model.nodes] == [1, 2]


@pytest.mark.parametrize("cell_id", [9007199254740992, "9007199254740992"])
def test_observablehq_document_rejects_unsafe_explicit_ids(
    cell_id: int | str,
) -> None:
    document = {"nodes": [{"id": cell_id, "mode": "md", "value": "unsafe"}]}

    with pytest.raises(ValueError, match="between 1 and 9007199254740991"):
        notebook_model_from_observablehq_document(
            cast(obs.types.ObservableDocument, document)
        )


def test_observablehq_document_rejects_oversized_decimal_strings() -> None:
    document = {"nodes": [{"id": "9" * 5000, "mode": "md", "value": "unsafe"}]}

    with pytest.raises(ValueError, match="between 1 and 9007199254740991"):
        notebook_model_from_observablehq_document(
            cast(obs.types.ObservableDocument, document)
        )


def test_observablehq_document_rejects_duplicate_explicit_ids() -> None:
    document = {
        "nodes": [
            {"id": 7, "mode": "md", "value": "first"},
            {"id": "7", "mode": "md", "value": "second"},
        ]
    }

    with pytest.raises(ValueError, match="Notebook cell ids must be unique: 7"):
        notebook_model_from_observablehq_document(
            cast(obs.types.ObservableDocument, document)
        )


def test_notebook_accepts_observablehq_document_nodes_with_files(
    document_title: DocumentTitle,
    script_tags: ScriptTags,
) -> None:
    nodes: list[obs.types.ObservableNode] = [
        {"id": 1, "mode": "js", "value": "answer = 42", "pinned": True},
    ]
    files: list[obs.types.ObservableFile] = [
        {
            "name": "rows.csv",
            "download_url": "https://static.example/rows.csv",
            "mime_type": "text/csv",
        }
    ]

    notebook = obs.Notebook.from_observablehq_document(
        {"nodes": nodes, "files": files, "title": "Raw nodes"},
        variables={"py_value": 7},
    )

    assert notebook.variables == {"py_value": 7}
    assert notebook.state.attachments["rows.csv"] == {
        "url": "https://static.example/rows.csv",
        "mimeType": "text/csv",
    }
    source = notebook.to_notebook_html()
    assert document_title(source) == "Raw nodes"
    [script] = script_tags(source)
    assert script["attrs"].get("type") == "application/vnd.observable.javascript"
    assert script["text"].strip() == "answer = 42"
