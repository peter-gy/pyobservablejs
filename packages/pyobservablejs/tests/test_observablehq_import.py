from __future__ import annotations

import json
import urllib.error
import urllib.request
from email.message import Message
from html.parser import HTMLParser
from typing import Any, NoReturn

import observablejs as obs
import pytest
from helpers import (
    DocumentTitle,
    ObservableHQResponseInstaller,
    ScriptTags,
    notebook_session,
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
    assert notebook_session(widget).get_state(["_options"]) == {
        "_options": {"show_source": False}
    }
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


def test_table_nodes_query_their_source_in_one_cell(script_tags: ScriptTags) -> None:
    notebook = obs.Notebook.from_observablehq_document(
        {
            "title": "Remote",
            "nodes": [
                {"id": 1, "mode": "js", "value": "rows = []"},
                {
                    "id": 2,
                    "mode": "table",
                    "pinned": True,
                    "data": {
                        "source": {"type": "cell", "name": "rows"},
                        "operations": {
                            "filter": [
                                {
                                    "type": "gt",
                                    "operands": [
                                        {"type": "column", "value": "day"},
                                        {"type": "date", "value": "2026-01-02"},
                                    ],
                                }
                            ],
                            "derive": [{"name": "double", "value": "row.n * 2"}],
                        },
                    },
                },
            ],
        }
    )

    assert [cell.id for cell in notebook.cells] == [1, 2]
    scripts = script_tags(notebook.to_html())
    assert "pinned" in scripts[1]["attrs"]
    source = scripts[1]["text"]
    assert '__query(rows, _operations, invalidation, "rows")' in source
    assert 'operands[1].value = new Date("2026-01-02")' in source
    assert "(row) => (\n    row.n * 2\n    )" in source


def test_named_file_table_nodes_define_their_rows(script_tags: ScriptTags) -> None:
    notebook = obs.Notebook.from_observablehq_document(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "table",
                    "name": "worldbank",
                    "pinned": True,
                    "data": {
                        "source": {"type": "FileAttachment", "name": "wb_tidy.csv"},
                        "display": {"mode": "none"},
                    },
                },
            ],
        }
    )

    (cell,) = notebook.cells
    assert cell.key == "worldbank"
    assert cell.defines == ("worldbank",)
    assert cell.files == ("wb_tidy.csv",)
    assert not cell.display
    source = script_tags(notebook.to_html())[0]["text"]
    assert '__query(FileAttachment("wb_tidy.csv"), _operations, invalidation)' in source


def test_table_nodes_without_a_source_are_empty() -> None:
    document: Any = {
        "title": "Remote",
        "nodes": [
            {
                "id": 1,
                "mode": "table",
                "data": {
                    "source": {"type": None, "name": None},
                    "operations": {"from": {"table": None}},
                },
            },
        ],
    }
    notebook = obs.Notebook.from_observablehq_document(document)

    assert [cell.id for cell in notebook.cells] == [1]
    assert "__query([], _operations, invalidation)" in notebook.cells[0].source


def test_notebook_from_observablehq_converts_chart_nodes_to_plot_auto(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "chart",
                    "name": "revenueChart",
                    "pinned": True,
                    "data": {
                        "source": {"type": "cell", "name": "orders"},
                        "config": {
                            "x": {"type": "field", "value": "order_date"},
                            "y": {"type": "field", "value": "revenue"},
                            "fx": {"type": "undefined"},
                            "fy": {"type": "field", "value": "category"},
                            "mark": {"type": "constant", "value": "area"},
                            "size": {"type": "undefined"},
                            "color": {"type": "field", "value": "category"},
                            "options": {"marginLeft": 60},
                        },
                    },
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/chart-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[0]["attrs"].get("type") == "application/vnd.observable.javascript"
    assert scripts[0]["attrs"].get("data-pyobservablejs-key") == "revenueChart"
    assert scripts[0]["attrs"].get("name") is None
    assert scripts[0]["text"].strip() == (
        'revenueChart = Plot.auto(await orders, {"x": "order_date", "y": "revenue", '
        '"fy": "category", "mark": "area", "color": "category"})'
        '.plot({"marginLeft": 60})'
    )
    assert widget.cells[0].key == "revenueChart"


def test_chart_options_configure_the_plot_apart_from_its_channels(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "chart",
                    "pinned": True,
                    "data": {
                        "source": {"type": "cell", "name": "rows"},
                        "config": {
                            "x": {"type": "field", "value": "year"},
                            "y": {
                                "type": "field",
                                "value": "life",
                                "reduce": "mean",
                            },
                            "fx": {"type": "undefined"},
                            "fy": {"type": "undefined"},
                            "mark": {"type": "constant", "value": "bar"},
                            "size": {"type": "undefined"},
                            "color": {"type": "field", "value": "region"},
                            "options": {
                                "x": {"grid": True, "label": "Year"},
                                "color": {"legend": True},
                                "height": 300,
                            },
                        },
                    },
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/chart-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[0]["text"].strip() == (
        'Plot.auto(await rows, {"x": "year", "y": {"value": "life", "reduce": "mean"}, '
        '"mark": "bar", "color": "region"}).plot({"x": {"grid": true, "label": "Year"}, '
        '"color": {"legend": true}, "height": 300})'
    )


def test_notebook_from_observablehq_converts_empty_chart_nodes(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "chart",
                    "data": {
                        "source": {"type": None, "name": None},
                        "config": {
                            "x": {"type": "undefined"},
                            "y": {"type": "undefined"},
                            "fx": {"type": "undefined"},
                            "fy": {"type": "undefined"},
                            "mark": {"type": "undefined"},
                            "size": {"type": "undefined"},
                            "color": {"type": "undefined"},
                            "options": {},
                        },
                    },
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/chart-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[0]["text"].strip() == "undefined"
    assert len(widget.cells) == 1


@pytest.mark.parametrize("mode", ["html", "md"])
def test_notebook_from_observablehq_converts_named_template_cells_to_outputs(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
    mode: str,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": mode,
                    "name": "templateCell",
                    "value": "Rendered template",
                },
                {
                    "id": 2,
                    "mode": "js",
                    "value": "templateCell",
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/template-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[0]["attrs"].get("output") == "templateCell"
    assert scripts[1]["text"].strip() == "templateCell"


def test_notebook_from_observablehq_converts_duckdb_sql_nodes(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "js",
                    "value": 'starDB = DuckDBClient.of({stars: FileAttachment("stars.parquet")})',
                },
                {
                    "id": 2,
                    "mode": "sql",
                    "name": "stars",
                    "pinned": True,
                    "value": "select * from stars",
                    "data": {
                        "source": {
                            "name": "starDB",
                            "type": "cell",
                            "dialect": "duckdb",
                        }
                    },
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/sql-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[1]["attrs"].get("type") == "application/sql"
    assert scripts[1]["attrs"].get("database") == "var:starDB"
    assert scripts[1]["attrs"].get("output") == "stars"
    assert scripts[1]["text"].strip() == "select * from stars"
    assert widget.cells[1].key == "stars"


def test_notebook_from_observablehq_converts_sql_database_nodes(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "js",
                    "value": 'import {db} from "@observablehq/google-merchandise-sales-data"',
                },
                {
                    "id": 2,
                    "mode": "sql",
                    "name": "clothing",
                    "pinned": True,
                    "value": "select * from items where category = 'Apparel'",
                    "data": {
                        "source": {
                            "name": "db",
                            "type": "cell",
                            "dialect": "sql",
                        }
                    },
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/sql-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[1]["attrs"].get("type") == "application/sql"
    assert scripts[1]["attrs"].get("database") == "var:db"
    assert scripts[1]["attrs"].get("output") == "clothing"
    assert (
        scripts[1]["text"].strip() == "select * from items where category = 'Apparel'"
    )


@pytest.mark.parametrize(
    ("source", "database"),
    [
        ({"type": "cell", "name": "rows", "dialect": "array"}, "var:rows"),
        ({"type": "cell", "name": "données"}, "var:données"),
        (
            {"type": "FileAttachment", "name": "Power_Plants.csv", "dialect": "csv"},
            "file:Power_Plants.csv",
        ),
        (
            {"type": "FileAttachment", "name": "chinook.db", "dialect": "sqlite"},
            "file:chinook.db",
        ),
        (
            {"type": "DatabaseClient", "name": "aj-server", "dialect": "postgres"},
            "aj-server",
        ),
        ({"type": None, "name": None}, None),
    ],
)
def test_sql_nodes_name_their_data_source(
    source: dict[str, str | None], database: str | None
) -> None:
    document: Any = {
        "title": "Remote",
        "nodes": [
            {
                "id": 1,
                "mode": "sql",
                "name": "summary",
                "value": "select 1",
                "data": {"source": source, "display": {"mode": "none"}},
            },
        ],
    }
    notebook = obs.Notebook.from_observablehq_document(document)

    (cell,) = notebook.cells
    assert (cell.key, cell.mode, cell.output) == ("summary", "sql", "summary")
    assert cell.source == "select 1"
    assert cell.database == database
    assert not cell.display


def test_notebook_from_observablehq_uses_cell_backed_sqlite_databases(
    observablehq_response: ObservableHQResponseInstaller,
    script_tags: ScriptTags,
) -> None:
    observablehq_response(
        {
            "title": "Remote",
            "nodes": [
                {
                    "id": 1,
                    "mode": "js",
                    "value": 'sampleDB = FileAttachment("chinook.db").sqlite()',
                },
                {
                    "id": 2,
                    "mode": "sql",
                    "pinned": True,
                    "value": "select * from customers",
                    "data": {
                        "source": {
                            "name": "sampleDB",
                            "type": "cell",
                            "dialect": "sqlite",
                        }
                    },
                },
            ],
        }
    )

    widget = obs.Notebook.from_observablehq("@d3/sql-view", timeout=1)

    scripts = script_tags(widget.to_html())
    assert scripts[0]["text"].strip() == (
        'sampleDB = FileAttachment("chinook.db").sqlite()'
    )
    assert scripts[1]["attrs"].get("type") == "application/sql"
    assert scripts[1]["attrs"].get("database") == "var:sampleDB"
    assert scripts[1]["text"].strip() == "select * from customers"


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
