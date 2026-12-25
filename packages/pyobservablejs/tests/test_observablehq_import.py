from __future__ import annotations

import json
import urllib.error
import urllib.request
from email.message import Message
from html.parser import HTMLParser
from typing import NoReturn

import observablejs as obs
import pytest
from helpers import (
    DocumentTitle,
    ObservableHQResponseInstaller,
    ScriptTags,
    wire_variables,
)


@pytest.mark.parametrize(
    ("specifier", "document_url"),
    [
        (
            "https://observablehq.com/@d3/bar-chart",
            "https://api.observablehq.com/document/@d3/bar-chart",
        ),
        (
            "https://observablehq.com/@d3/bar-chart/2",
            "https://api.observablehq.com/document/@d3/bar-chart/2",
        ),
        (
            "https://observablehq.com/@d3/bar-chart@latest",
            "https://api.observablehq.com/document/@d3/bar-chart@latest",
        ),
        (
            "https://observablehq.com/d/1234567890abcdef",
            "https://api.observablehq.com/document/1234567890abcdef",
        ),
        (
            "https://api.observablehq.com/document/@d3/bar-chart",
            "https://api.observablehq.com/document/@d3/bar-chart",
        ),
        (
            "https://api.observablehq.com/document/1234567890abcdef",
            "https://api.observablehq.com/document/1234567890abcdef",
        ),
        (
            "@d3/bar-chart",
            "https://api.observablehq.com/document/@d3/bar-chart",
        ),
        (
            "1234567890abcdef",
            "https://api.observablehq.com/document/1234567890abcdef",
        ),
        (
            "observable:@d3/bar-chart@12",
            "https://api.observablehq.com/document/@d3/bar-chart@12",
        ),
    ],
)
def test_observablehq_specifier_fetches_the_document_api(
    observablehq_response: ObservableHQResponseInstaller,
    specifier: str,
    document_url: str,
) -> None:
    requests = observablehq_response(
        {"id": "1234567890abcdef", "version": 12, "title": "Remote", "nodes": []}
    )

    obs.Notebook.from_observablehq(specifier, timeout=1).close()

    assert requests == [(document_url, 1)]


@pytest.mark.parametrize(
    ("specifier", "message"),
    [
        ("@d3/bar-chart@8", "different notebook revision"),
        ("fedcba9876543210", "different notebook for"),
    ],
)
def test_observablehq_rejects_a_document_for_another_pin(
    observablehq_response: ObservableHQResponseInstaller,
    specifier: str,
    message: str,
) -> None:
    observablehq_response({"id": "1234567890abcdef", "version": 7, "nodes": []})

    with pytest.raises(ValueError, match=message):
        obs.Notebook.from_observablehq(specifier, timeout=1)


def test_observablehq_http_failure_names_the_document_url(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(request: urllib.request.Request, **_kwargs: object) -> NoReturn:
        raise urllib.error.HTTPError(
            request.full_url, 404, "Not Found", Message(), None
        )

    monkeypatch.setattr("urllib.request.urlopen", refuse)

    with pytest.raises(
        OSError,
        match="https://api.observablehq.com/document/@example/private: HTTP 404",
    ):
        obs.Notebook.from_observablehq("@example/private", timeout=1)


def test_observablehq_rejects_non_observable_specifier() -> None:
    with pytest.raises(ValueError, match="Invalid ObservableHQ notebook specifier"):
        obs.Notebook.from_observablehq("https://example.com/@d3/bar-chart")


def test_notebook_from_observablehq_fetches_source_and_remote_attachments(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
    document_title: DocumentTitle,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [{"id": 1, "mode": "js", "value": "answer = 42"}],
            "files": [
                {
                    "name": "data.csv",
                    "download_url": "https://static.example/data.csv",
                }
            ],
        }
    )

    widget = obs.Notebook.from_observablehq(
        "https://observablehq.com/@d3/bar-chart",
        timeout=1,
        files={"local.csv": "https://example.test/local.csv"},
    )

    source = widget.to_html()
    scripts = script_tags(source)
    assert document_title(source) == "Remote"
    assert scripts[0]["attrs"].get("type") == "application/vnd.observable.javascript"
    assert scripts[0]["text"].strip() == "answer = 42"
    assert set(widget.state.files) == {"data.csv", "local.csv"}
    assert widget.state.files["data.csv"]["url"] == "https://static.example/data.csv"
    assert widget.state.files["local.csv"]["url"] == "https://example.test/local.csv"
    assert widget.runtime_profile == "observable"
    assert len(widget.cells) == 1
    assert widget.cells.keys() == ("cell-1",)
    assert widget.cells["cell-1"] is widget.cells[0]


def test_imported_keys_cover_unnamed_cells_and_survive_binding_and_html() -> None:
    with obs.Notebook.from_observablehq_document(
        {
            "nodes": [
                {"id": 8, "mode": "js", "value": "chart = rows.length"},
                {"id": 3, "mode": "js", "value": "rows = [{x: 1}]"},
                {"id": 1, "mode": "md", "value": "# Report"},
                {"id": 9, "mode": "md", "name": "caption", "value": "Results"},
            ]
        }
    ) as notebook:
        assert notebook.cells.keys() == ("cell-8", "cell-3", "cell-1", "caption")
        with (
            notebook.with_variables(rows=[{"x": 2}]) as bound,
            obs.Notebook.from_html(notebook.to_html()) as restored,
        ):
            for candidate in (notebook, bound, restored):
                assert candidate.cells.keys() == notebook.cells.keys()
                assert candidate.cells["cell-8"] is candidate.cells[0]
            view = restored.view("cell-1", "cell-8")
            try:
                assert tuple(view.cells) == (restored.cells[0], restored.cells[2])
            finally:
                view.close()
            assert notebook.variables == {}
            assert bound.variables == {"rows": ({"x": 2},)}


def test_observablehq_preserves_source_profile_and_resolutions_across_html():
    class Metadata(HTMLParser):
        def __init__(self):
            super().__init__()
            self.origin: object = None

        def handle_starttag(self, tag, attrs):
            if tag == "notebook":
                self.origin = json.loads(dict(attrs)["data-pyobservablejs-origin"])

    source = 'import {checkbox} from "@jashkenas/inputs"'
    notebook = obs.Notebook.from_observablehq_document(
        {
            "id": "0123456789abcdef",
            "version": 42,
            "nodes": [{"id": 1, "mode": "js", "value": source}],
            "resolutions": [
                {
                    "type": "notebook",
                    "specifier": "@jashkenas/inputs",
                    "value": "abcdef0123456789@12",
                }
            ],
        }
    )
    restored = obs.Notebook.from_html(notebook.to_html())
    try:
        for current in (notebook, restored):
            assert current.cells[0].source == source
            assert current.runtime_profile == "observable"
            metadata = Metadata()
            metadata.feed(current.to_html())
            assert metadata.origin == {
                "format": "classic",
                "id": "0123456789abcdef",
                "version": 42,
                "resolutions": {"@jashkenas/inputs": "abcdef0123456789@12"},
            }
        with pytest.raises(
            ValueError, match="Reserved Observable runtime name: 'require'"
        ):
            restored.variables.update({"require": "shadowed"})
    finally:
        restored.close()
        notebook.close()


def test_notebook_from_observablehq_initial_variables_serialize_to_frontend_state(
    observablehq_response: ObservableHQResponseInstaller,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [{"id": 1, "mode": "js", "value": "py_answer + 1"}],
        }
    )

    widget = obs.Notebook.from_observablehq(
        "@d3/bar-chart",
        timeout=1,
        variables={"py_answer": 7},
    )

    assert widget.variables == {"py_answer": 7}
    assert wire_variables(widget) == {"py_answer": 7}
