from __future__ import annotations

import inspect
import os
import pathlib
from collections.abc import Mapping
from importlib.metadata import version as package_version
from typing import (
    Any,
    assert_type,
    cast,
)

import observablejs as obs
import pytest
import traitlets
from helpers import (
    DocumentTitle,
    ScriptTags,
    decode_data_url,
    line_indent,
    notebook_session,
)


def test_public_namespace_is_small() -> None:
    expected_public = {
        "NOTEBOOK_THEMES",
        "Cell",
        "Notebook",
        "NotebookCell",
        "NotebookView",
        "html",
        "js",
        "md",
        "ojs",
        "sql",
        "tsx",
        "types",
        "errors",
    }
    assert set(obs.__all__) == expected_public
    assert {name for name in dir(obs) if not name.startswith("_")} == expected_public


def test_public_object_discovery_matches_ownership_model() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    view = notebook.view()
    inherited = set(dir(traitlets.HasTraits))

    try:
        assert {
            name
            for name in dir(notebook)
            if not name.startswith("_") and name not in inherited
        } == {
            "cells",
            "close",
            "data",
            "files",
            "from_file",
            "from_html",
            "from_observablehq",
            "from_observablehq_document",
            "graph",
            "render_html",
            "render_png",
            "runtime_profile",
            "source_document",
            "state",
            "theme",
            "title",
            "to_html",
            "variables",
            "view",
            "with_variables",
        }
        assert {
            name for name in dir(notebook.cells["answer"]) if not name.startswith("_")
        } == {
            "data",
            "database",
            "databases",
            "defines",
            "display",
            "downstream",
            "error",
            "files",
            "format",
            "id",
            "imports",
            "index",
            "key",
            "mode",
            "output",
            "pinned",
            "references",
            "secrets",
            "since",
            "source",
            "upstream",
            "urls",
        }
        assert not hasattr(view, "variables")
    finally:
        notebook.close()


def test_objects_have_short_representations() -> None:
    with obs.Notebook(
        obs.ojs("answer = 42", key="answer"),
        obs.md("Text"),
        title="Demo",
        variables={"rate": 2},
        files={"rows.csv": "https://example.test/rows.csv"},
    ) as notebook:
        view = notebook.view("answer")
        assert [
            repr(item)
            for item in (
                notebook,
                notebook.cells,
                notebook.cells["answer"],
                notebook.cells[1],
                notebook.variables,
                notebook.files,
                notebook.files["rows.csv"],
                view,
                view.data["answer"]["items"][0].select("a", "b")[10:20],
            )
        ] == [
            "Notebook('Demo', cells=2)",
            "Cells(['answer', 1])",
            "NotebookCell('answer', mode='ojs')",
            "NotebookCell(1, mode='md')",
            "Variables(['rate'])",
            "Files(['rows.csv'])",
            "FileReference('rows.csv')",
            "NotebookView('Demo', cells=['answer'])",
            "AsyncDataReference('answer')['items'][0].select('a', 'b')[10:20]",
        ]


def test_displaying_a_notebook_shows_a_view() -> None:
    with obs.Notebook(obs.ojs("answer = 42", key="answer")) as notebook:
        data, _metadata = notebook._repr_mimebundle_()
        model = data["application/vnd.jupyter.widget-view+json"]["model_id"]
        views = [
            resource
            for resource in notebook._controller._resources
            if isinstance(resource, obs.NotebookView)
        ]
        assert [view.model_id for view in views] == [model]
        assert tuple(views[0].cells) == tuple(notebook.cells)


def test_advanced_types_are_namespaced_and_complete() -> None:
    assert set(obs.types.__all__) == {
        "AsyncDataReference",
        "AsyncFileReference",
        "BrowserErrorValue",
        "CellError",
        "CellFormat",
        "CellMode",
        "CellResult",
        "CellSelector",
        "CellStatus",
        "ColumnInfo",
        "DataCatalog",
        "DataDescription",
        "DataReference",
        "DataSource",
        "DatasetInfo",
        "DependencyEdge",
        "ErrorPhase",
        "FileInput",
        "FileReference",
        "FileSnapshot",
        "FileSpec",
        "ImportBinding",
        "ImportInfo",
        "NotebookGraph",
        "NotebookState",
        "NotebookTheme",
        "ObservableAttachment",
        "ObservableBody",
        "ObservableCell",
        "ObservableClassicDocument",
        "ObservableData",
        "ObservableDisplay",
        "ObservableDocument",
        "ObservableFile",
        "ObservableNode",
        "ObservableNotebookModel",
        "ObservablePageDocument",
        "ObservableResolution",
        "ObservableSource",
        "Theme",
        "ThemePair",
        "ThemeSnapshot",
        "ViewError",
        "ViewState",
    }
    assert all(hasattr(obs.types, name) for name in obs.types.__all__)


def test_state_traits_have_public_static_types() -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42", key="answer"),
        files={"data.csv": "https://example.test/data.csv"},
    )
    view = notebook.view()

    assert_type(notebook.state, obs.types.NotebookState)
    assert_type(view.state, obs.types.ViewState)
    assert_type(view.graph, obs.types.NotebookGraph | None)
    assert_type(notebook.graph, obs.types.NotebookGraph)
    assert_type(notebook.data["answer"], obs.types.DataReference)
    assert_type(view.data["answer"][0], obs.types.AsyncDataReference)
    assert_type(view.datasets, tuple[obs.types.DatasetInfo, ...])
    assert_type(view.diagnostics, tuple[obs.errors.Diagnostic, ...])
    attachment = notebook.state.files["data.csv"]
    assert_type(attachment, obs.types.FileSnapshot)
    assert_type(attachment.get("url"), str | None)
    mapping: Mapping[str, str | int] = attachment
    assert mapping["url"] == "https://example.test/data.csv"


def test_file_spec_matches_browser_attachment_fields() -> None:
    assert obs.types.FileSpec.__required_keys__ == frozenset({"url"})
    assert obs.types.FileSpec.__optional_keys__ == frozenset(
        {"mimeType", "lastModified", "size"}
    )


def test_file_mapping_requires_a_url() -> None:
    with pytest.raises(
        ValueError,
        match=r"file mapping for 'rows\.csv' must contain a string 'url'",
    ):
        obs.Notebook(files={"rows.csv": cast(Any, {"path": "rows.csv"})})


def test_file_mapping_requires_a_string_url() -> None:
    with pytest.raises(
        TypeError,
        match=r"file mapping for 'rows\.csv' 'url' must be a string",
    ):
        obs.Notebook(files={"rows.csv": cast(Any, {"url": 42})})


def test_file_mapping_keeps_browser_attachment_fields() -> None:
    notebook = obs.Notebook(
        files={
            "rows.csv": cast(
                Any,
                {
                    "url": "https://example.test/rows.csv",
                    "path": "rows.csv",
                },
            )
        }
    )

    expected = {
        "rows.csv": {"mimeType": "text/csv", "url": "https://example.test/rows.csv"}
    }
    assert notebook.state.files == expected
    assert notebook_session(notebook).get_state(["_attachments"]) == {
        "_attachments": expected
    }
    notebook.close()


def test_windows_drive_path_strings_are_local_files(tmp_path: pathlib.Path) -> None:
    if os.name == "nt":
        path = tmp_path / "rows.csv"
        value = str(path)
    else:
        value = r"C:\data\rows.csv"
        path = tmp_path / value
    path.write_text("value\n42\n", encoding="utf-8")

    notebook = obs.Notebook(
        files={"rows.csv": value},
        base_path=tmp_path,
    )

    assert decode_data_url(notebook.state.files["rows.csv"]["url"])[1] == (
        b"value\n42\n"
    )
    notebook.close()


def test_version_matches_package_metadata() -> None:
    assert obs.__version__ == package_version("pyobservablejs")


def test_notebook_themes_match_notebook_kit_theme_names() -> None:
    assert obs.NOTEBOOK_THEMES == (
        "air",
        "coffee",
        "cotton",
        "deep-space",
        "glacier",
        "ink",
        "midnight",
        "near-midnight",
        "ocean-floor",
        "parchment",
        "slate",
        "stark",
        "sun-faded",
    )


@pytest.mark.parametrize(
    ("apis", "parameter_names", "first_kind"),
    [
        pytest.param(
            (obs.Notebook,),
            (
                "cells",
                "title",
                "theme",
                "variables",
                "files",
                "imports",
                "base_path",
                "show_pinned_source",
            ),
            inspect.Parameter.VAR_POSITIONAL,
            id="Notebook",
        ),
        pytest.param(
            (obs.Notebook.from_html,),
            (
                "source",
                "base_path",
                "variables",
                "files",
                "imports",
                "show_pinned_source",
            ),
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            id="from_html",
        ),
        pytest.param(
            (obs.Notebook.from_file,),
            ("path", "variables", "files", "imports", "show_pinned_source"),
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            id="from_file",
        ),
        pytest.param(
            (obs.Notebook.from_observablehq,),
            (
                "specifier",
                "variables",
                "files",
                "imports",
                "show_pinned_source",
                "timeout",
            ),
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            id="from_observablehq",
        ),
        pytest.param(
            (obs.Notebook.from_observablehq_document,),
            (
                "document",
                "title",
                "variables",
                "files",
                "imports",
                "show_pinned_source",
            ),
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            id="from_observablehq_document",
        ),
        pytest.param(
            (obs.ojs, obs.js, obs.tsx, obs.md, obs.html),
            ("source", "key", "display", "raw", "id", "pinned", "output"),
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            id="cell_helpers",
        ),
        pytest.param(
            (obs.sql,),
            (
                "source",
                "key",
                "display",
                "raw",
                "id",
                "pinned",
                "output",
                "database",
                "since",
            ),
            inspect.Parameter.POSITIONAL_OR_KEYWORD,
            id="sql_helper",
        ),
    ],
)
def test_public_api_signatures_keep_keyword_only_options(
    apis: tuple[Any, ...],
    parameter_names: tuple[str, ...],
    first_kind: Any,
) -> None:
    for api in apis:
        parameters = tuple(inspect.signature(api).parameters.values())
        assert tuple(parameter.name for parameter in parameters) == parameter_names
        assert parameters[0].kind is first_kind
        assert all(
            parameter.kind is inspect.Parameter.KEYWORD_ONLY
            for parameter in parameters[1:]
        )


def test_cell_options_serialize_to_notebook_html(
    script_tags: ScriptTags,
) -> None:
    notebook = obs.Notebook(
        obs.sql(
            "SELECT * FROM tracks",
            key="tracks",
            display=False,
            id=7,
            pinned=True,
            output="tracks",
            database="file:chinook.db",
            since="2026-01-02",
        ),
        obs.Cell("print(1)", mode="python", format="json"),
    )

    query, loader = script_tags(notebook.to_html())
    assert query["text"].strip() == "SELECT * FROM tracks"
    assert query["attrs"] == {
        "id": "7",
        "type": "application/sql",
        "data-pyobservablejs-key": "tracks",
        "pinned": "",
        "hidden": "",
        "database": "file:chinook.db",
        "output": "tracks",
        "since": "2026-01-02",
    }
    assert loader["attrs"]["format"] == "json"


def test_implicit_cell_ids_skip_explicit_ids(script_tags: ScriptTags) -> None:
    notebook = obs.Notebook(
        obs.ojs("first = 1", id=2),
        obs.ojs("second = 2"),
        obs.ojs("third = 3", id=5),
        obs.ojs("fourth = 4"),
    )

    scripts = script_tags(notebook.to_html())

    assert [script["attrs"].get("id") for script in scripts] == ["2", "3", "5", "6"]


@pytest.mark.parametrize("cell_id", [0, -1, 9007199254740992])
def test_cell_rejects_ids_outside_the_javascript_safe_range(cell_id: int) -> None:
    with pytest.raises(ValueError, match="between 1 and 9007199254740991"):
        obs.ojs("answer = 42", id=cell_id)


def test_implicit_cell_ids_wrap_after_the_largest_safe_id(
    script_tags: ScriptTags,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("maximum = 1", id=9007199254740991),
        obs.ojs("first = 2"),
        obs.ojs("second = 3"),
    )

    scripts = script_tags(notebook.to_html())

    assert [script["attrs"].get("id") for script in scripts] == [
        "9007199254740991",
        "1",
        "2",
    ]


def test_notebook_rejects_duplicate_explicit_cell_ids() -> None:
    with pytest.raises(ValueError, match="Notebook cell ids must be unique: 7"):
        obs.Notebook(
            obs.ojs("first = 1", id=7),
            obs.ojs("second = 2", id=7),
        )


def test_show_pinned_source_sets_renderer_option() -> None:
    notebook = obs.Notebook(
        obs.ojs("plain = 1", pinned=False),
        obs.ojs("answer = 42", pinned=True),
        show_pinned_source=True,
    )

    state = notebook_session(notebook).get_state(["_options", "_spec"])
    assert state["_options"] == {"show_source": True}
    assert [cell["pinned"] for cell in state["_spec"]["cells"]] == [False, True]


def test_notebook_sources_expose_their_runtime_profile() -> None:
    notebooks = [
        obs.Notebook(),
        obs.Notebook.from_html("<!doctype html><notebook></notebook>"),
    ]

    assert [notebook.runtime_profile for notebook in notebooks] == [
        "notebook-kit",
        "notebook-kit",
    ]


def test_cell_and_helpers_share_one_first_class_schema() -> None:
    options: Any = {
        "key": "answer",
        "display": False,
        "raw": True,
        "id": 7,
        "pinned": True,
        "output": "answer",
    }

    assert obs.tsx("<b>42</b>", **options) == obs.Cell(
        "<b>42</b>", mode="tsx", **options
    )
    assert obs.sql("SELECT 42", **options) == obs.Cell(
        "SELECT 42", mode="sql", database="var:db", **options
    )


def test_cell_validates_mode_at_construction() -> None:
    bad_mode: Any = "unknown"
    with pytest.raises(ValueError, match="Unsupported Observable cell mode"):
        obs.Cell("answer = 42", mode=bad_mode)


def test_cell_helpers_require_source_strings() -> None:
    source: Any = obs.ojs("answer = 42")

    with pytest.raises(TypeError, match="cell source must be a string"):
        obs.ojs(source)


@pytest.mark.parametrize("theme", obs.NOTEBOOK_THEMES)
def test_notebook_accepts_shipped_notebook_kit_themes(
    theme: obs.types.NotebookTheme,
    document_title: DocumentTitle,
) -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42"), title="Demo", theme=theme)

    source = notebook.to_html()

    assert document_title(source) == "Demo"
    assert notebook.theme == theme
    assert f'<notebook theme="{theme}">' in source


def test_notebook_theme_mapping_normalizes_and_serializes() -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42"),
        theme=cast(Any, {"light": " Cotton ", "dark": "Near-Midnight"}),
    )

    assert notebook.theme == {"light": "cotton", "dark": "near-midnight"}
    assert '<notebook theme="light-dark(cotton, near-midnight)">' in (
        notebook.to_html()
    )


@pytest.mark.parametrize(
    "theme",
    [
        "unknown",
        {"light": "air"},
        {"light": "air", "dark": "slate", "extra": "coffee"},
        {"light": "air", "dark": "unknown"},
    ],
)
def test_notebook_rejects_unsupported_themes(theme: Any) -> None:
    with pytest.raises((TypeError, ValueError), match="theme|Unsupported"):
        obs.Notebook(obs.ojs("answer = 42"), theme=theme)


def test_closed_notebook_rejects_theme_mutation() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42"), theme="air")
    notebook.close()

    with pytest.raises(RuntimeError, match="Notebook is closed"):
        cast(Any, notebook).theme = "slate"

    assert notebook.theme == "air"
    assert '<notebook theme="air">' in notebook.to_html()


def test_source_backed_notebook_theme_trait_is_source_owned() -> None:
    source = """<!doctype html>
<notebook theme="coffee">
  <script id="1">answer = 42</script>
</notebook>
"""
    notebook = obs.Notebook.from_html(source)

    with pytest.raises(Exception, match="source HTML"):
        cast(Any, notebook).theme = {"light": "cotton", "dark": "slate"}

    assert notebook.theme == "coffee"
    assert notebook.to_html() == source


def test_notebook_from_html_rejects_unsupported_theme() -> None:
    with pytest.raises(ValueError, match="Unsupported Notebook Kit theme"):
        obs.Notebook.from_html("<notebook theme='unknown'></notebook>")


def test_cell_raw_controls_serialized_source_dedenting(
    script_tags: ScriptTags,
) -> None:
    raw_script = script_tags(
        obs.Notebook(obs.ojs("  answer = 42", raw=True)).to_html()
    )[0]["text"]
    dedented_script = script_tags(obs.Notebook(obs.ojs("  answer = 42")).to_html())[0][
        "text"
    ]

    assert (
        line_indent(raw_script, "answer = 42")
        - line_indent(dedented_script, "answer = 42")
        == 2
    )


def test_public_api_rejects_unknown_constructor_options() -> None:
    bad_ojs: Any = obs.ojs
    bad_notebook: Any = obs.Notebook
    bad_from_html: Any = obs.Notebook.from_html
    bad_from_observablehq: Any = obs.Notebook.from_observablehq

    with pytest.raises(TypeError, match="positional"):
        bad_ojs("answer = 42", "answer")
    with pytest.raises(TypeError, match="unknown_option"):
        bad_notebook(obs.ojs("answer = 42"), unknown_option=True)
    with pytest.raises(TypeError, match="unknown_option"):
        bad_from_html("<notebook></notebook>", unknown_option=True)
    with pytest.raises(TypeError, match="unknown_option"):
        bad_from_observablehq("@d3/bar-chart", unknown_option=True)


def test_notebook_requires_explicit_cell_helpers() -> None:
    source: Any = "answer = 42"
    with pytest.raises(TypeError, match="obs.Cell or a cell helper"):
        obs.Notebook(source)


def test_arguments_of_the_wrong_shape_explain_the_right_one() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    with pytest.raises(TypeError, match="files must map attachment names"):
        obs.Notebook(files=cast(Any, ["rows.csv"]))
    with pytest.raises(TypeError, match="separate arguments"):
        notebook.view(cast(Any, ["answer"]))
    with pytest.raises(TypeError, match="separate arguments"):
        notebook.view().data["answer"].select(cast(Any, ["a", "b"]))


def test_the_title_can_precede_the_notebook_element() -> None:
    notebook = obs.Notebook.from_html(
        "<!doctype html><title>Report</title>"
        "<notebook><script>const a = 1;</script></notebook>"
    )
    assert notebook.title == "Report"
