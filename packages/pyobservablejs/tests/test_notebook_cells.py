from __future__ import annotations

import json
import re
from typing import Any, cast

import observablejs as obs
import pytest
import traitlets
from helpers import (
    BrowserGraphCellBuilder,
    BrowserGraphSync,
    BrowserValueSync,
    ScriptTags,
    notebook_session,
)
from IPython.core.formatters import DisplayFormatter


@pytest.mark.parametrize("scale", [True, "2", 0, -1, float("nan"), float("inf")])
def test_png_rejects_invalid_scale_before_starting_browser(
    scale: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected_process(*args: Any, **kwargs: Any) -> None:
        pytest.fail("Invalid scale must be rejected before starting a browser")

    monkeypatch.setattr("subprocess.Popen", unexpected_process)
    with obs.Notebook(obs.md("# Chart")) as notebook:
        expected = TypeError if isinstance(scale, bool | str) else ValueError
        with pytest.raises(expected, match="scale must be a positive finite number"):
            notebook.render.png(scale=scale)


def test_cell_defaults_to_observable_js_and_dedents(script_tags: ScriptTags) -> None:
    item = obs.ojs(
        """
        answer = 42
        """
    )

    scripts = script_tags(obs.Notebook(item).to_notebook_html())
    assert scripts[0]["attrs"].get("type") == "application/vnd.observable.javascript"
    assert scripts[0]["text"].strip() == "answer = 42"


def test_notebook_rejects_list_wrapped_cells() -> None:
    bad_cells: Any = [obs.ojs("answer = 42")]
    with pytest.raises(TypeError, match="obs.Cell or a cell helper"):
        obs.Notebook(bad_cells)


def test_notebook_returns_stable_cell_handles() -> None:
    widget = obs.Notebook(
        obs.md("# Title", key="title"),
        obs.ojs("answer = 42", key="answer"),
        title="Composed",
    )

    answer = widget.cells["answer"]
    assert widget.cells["answer"] is answer
    assert len(widget.cells) == 2
    assert [cell.key for cell in widget.cells] == ["title", "answer"]
    assert [cell.index for cell in widget.cells] == [0, 1]
    assert [cell.id for cell in widget.cells] == [1, 2]
    assert widget.cells["answer"].key == "answer"
    assert answer is widget.cells[1]


def test_notebook_cell_lookup_accepts_keys_and_rejects_metadata_selectors() -> None:
    notebook = obs.Notebook(
        obs.ojs("first = 1", key="first"),
        obs.ojs("last = 2", key="last"),
    )

    with pytest.raises(KeyError, match="Unknown Observable cell key"):
        notebook.cells["missing"]
    assert notebook.cells[0] is notebook.cells["first"]
    for selector in (True, None, 1.5):
        with pytest.raises(TypeError, match="cell selection"):
            cast(Any, notebook.cells)[selector]


def test_selected_view_keys_preserve_order_and_exclude_other_cells() -> None:
    with obs.Notebook(
        obs.ojs("first = 1", key="first"),
        obs.md("Anonymous"),
        obs.ojs("last = 2", key="last"),
    ) as notebook:
        view = notebook.view("last", notebook.cells[1])
        try:
            assert view.cells.keys() == ("last",)
            assert view.cells["last"] is notebook.cells["last"]
            assert view.cells[0] is notebook.cells[1]
            with pytest.raises(KeyError, match="Unknown Observable cell key"):
                view.cells["first"]
        finally:
            view.close()


def test_notebook_view_calls_create_distinct_stable_display_models() -> None:
    notebook = obs.Notebook(
        obs.md("# Title", key="title"),
        obs.ojs("answer = 42", key="answer"),
    )
    first = notebook.view()
    second = notebook.view()

    formatter = DisplayFormatter()
    first_id = _display_model_id(formatter, first)

    assert first is not second
    assert first_id != _display_model_id(formatter, second)
    assert _display_model_id(formatter, first) == first_id


def test_notebook_is_controller_and_notebook_view_is_displayable() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42"))
    view = notebook.view()
    formatter = DisplayFormatter()

    notebook_data, _metadata = formatter.format(notebook)
    view_data, _metadata = formatter.format(view)

    assert "application/vnd.jupyter.widget-view+json" not in notebook_data
    assert "application/vnd.jupyter.widget-view+json" in view_data


def test_notebook_view_serializes_session_and_cell_selection() -> None:
    notebook = obs.Notebook(
        obs.md("# Title", key="title"),
        obs.ojs("answer = 42", key="answer"),
    )
    full = notebook.view()
    selected = notebook.view("answer", "title")
    session = notebook_session(notebook)
    state = selected.get_state(["_session", "_cell_indexes"])

    assert session.get_state(["_model_role"]) == {"_model_role": "session"}
    assert tuple(full.cells) == tuple(notebook.cells)
    assert selected.notebook is notebook
    assert tuple(selected.cells) == tuple(notebook.cells)
    assert state == {
        "_session": f"anywidget:{session.model_id}",
        "_cell_indexes": [0, 1],
    }


def test_notebook_view_capture_state_defaults_and_can_be_disabled() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    options: obs.types.NotebookViewOptions = {"capture_state": False}

    default_view = notebook.view()
    view = notebook.view(**options)

    assert default_view.get_state(["_capture_state"]) == {"_capture_state": True}
    assert view.get_state(["_capture_state"]) == {"_capture_state": False}
    assert view.state.input_revision is None
    assert view.state.results == ()


def test_disabled_capture_ignores_incoming_browser_readback(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view(capture_state=False)
    initial_state = view.state
    observed_states: list[obs.types.ViewState] = []
    view.observe(
        lambda change: observed_states.append(cast(obs.types.ViewState, change["new"])),
        names="state",
    )

    browser_value_sync(view, {"answer": 42})

    assert view.state is initial_state
    assert observed_states == []


def test_notebook_view_options_validate_dynamic_inputs() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))

    with pytest.raises(TypeError, match="capture_state must be a boolean"):
        notebook.view(capture_state=cast(Any, "no"))
    with pytest.raises(TypeError, match="unexpected Notebook view option 'unknown'"):
        notebook.view(**cast(Any, {"unknown": True}))


def test_selected_view_readback_uses_notebook_order(
    browser_value_sync: BrowserValueSync,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("a = 1", key="a"),
        obs.ojs("b = 2", key="b"),
        obs.ojs("c = 3", key="c"),
    )
    view = notebook.view("c", "a")
    browser_value_sync(view, {"c": 3}, index=2)
    browser_value_sync(view, {"a": 1}, index=0)

    assert [cell.index for cell in view.cells] == [0, 2]
    assert view.get_state(["_cell_indexes"])["_cell_indexes"] == [0, 2]
    assert [(result.cell.key, result.values) for result in view.state.results] == [
        ("a", {"a": 1}),
        ("c", {"c": 3}),
    ]


def test_notebook_view_validates_selections() -> None:
    answer = obs.ojs("answer = 42", key="answer")
    extra = obs.ojs("extra = answer + 1", key="extra")
    notebook = obs.Notebook(answer, extra)
    other = obs.Notebook(obs.ojs("other = 1", key="other"))

    assert tuple(notebook.view("answer").cells) == (notebook.cells["answer"],)
    assert tuple(notebook.view(answer).cells) == (notebook.cells["answer"],)
    selected = notebook.view(notebook.cells["extra"])
    assert selected.notebook is notebook
    assert tuple(selected.cells) == (notebook.cells["extra"],)
    assert tuple(notebook.view(answer, notebook.cells["extra"]).cells) == tuple(
        notebook.cells
    )
    with pytest.raises(ValueError, match="distinct cells"):
        notebook.view(answer, "answer")
    with pytest.raises(ValueError, match="another Notebook"):
        notebook.view(other.cells["other"])
    with pytest.raises(KeyError, match="Unknown Observable cell key"):
        notebook.view("missing")
    with pytest.raises(ValueError, match="require a key"):
        notebook.view(obs.ojs("anonymous = 1"))
    for selection in (0, True, ["answer"], {"answer"}):
        with pytest.raises(TypeError, match="cell selector"):
            cast(Any, notebook.view)(selection)
    with pytest.raises(TypeError, match="unexpected Notebook view option 'cells'"):
        cast(Any, notebook.view)(cells=["answer"])


def test_cell_and_view_objects_are_created_by_notebook_factories() -> None:
    with pytest.raises(TypeError, match="accessed through notebook.cells"):
        obs.NotebookCell()
    with pytest.raises(TypeError, match="created with Notebook.view"):
        obs.NotebookView()


def test_notebook_view_session_trait_rejects_a_public_notebook() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    view = notebook.view()

    with pytest.raises(traitlets.TraitError, match="expected a _NotebookSession"):
        view.set_trait("_session", notebook)

    assert view.notebook is notebook


def test_notebook_view_rejects_a_different_private_session() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    other = obs.Notebook(obs.ojs("other = 1", key="other"))
    view = notebook.view()

    with pytest.raises(traitlets.TraitError, match="owning Notebook"):
        view.set_trait("_session", notebook_session(other))

    assert view.notebook is notebook
    assert tuple(view.cells) == tuple(notebook.cells)


def test_notebook_view_rejects_an_empty_wire_selection() -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()

    with pytest.raises(traitlets.TraitError, match="non-empty"):
        view.set_state({"_cell_indexes": []})


def test_notebook_graph_exposes_symbolic_cell_metadata(
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("a = 1", key="a"),
        obs.ojs("b = a + rows.length", key="b"),
        variables={"rows": [{"x": 1}]},
    )
    view = notebook.view()
    browser_graph_sync(
        view,
        cells=[
            browser_graph_cell(
                "a",
                defines=["a"],
                output="a",
                runtime_outputs=["a"],
            ),
            browser_graph_cell(
                "b",
                defines=["b"],
                references=["a", "rows"],
                output="b",
                runtime_outputs=["b"],
            ),
        ],
        edges=[("a", "b", "a")],
    )

    graph = view.state.graph

    assert graph is not None
    assert graph.defines == ("a", "b")
    assert graph.references == ("a", "rows")
    assert graph.external_references == ("rows",)
    assert graph.cell("a").key == "a"
    assert graph.cell("b").key == "b"
    with pytest.raises(KeyError, match="Unknown Observable cell key"):
        graph.cell("missing")
    assert graph.cell_for_variable("a").key == "a"
    assert graph.cell_for_variable("b").key == "b"
    assert [
        edge.variable
        for edge in graph.edges
        if edge.source is graph.cell_for_variable("a")
        and edge.target is graph.cell_for_variable("b")
    ] == ["a"]
    assert notebook.cells["b"].key == "b"


def test_view_graph_waits_for_a_complete_snapshot() -> None:
    view = obs.Notebook().view()

    assert view.state.graph is None

    view.set_trait(
        "_readback",
        {
            "revision": 1,
            "input_revision": None,
            "settled_revision": None,
            "pending": False,
            "graph": {"cells": [], "edges": []},
            "results": {},
            "errors": [],
        },
    )

    assert view.state.graph == obs.NotebookGraph(cells=(), edges=())


@pytest.mark.parametrize("transport", ["trait", "frontend"])
def test_view_readback_rejects_an_out_of_order_browser_snapshot(transport: str) -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()

    def receive(wire: dict[str, Any]) -> None:
        if transport == "frontend":
            view.set_state({"_readback": wire})
        else:
            view.set_trait("_readback", wire)

    receive(
        {
            "revision": 2,
            "input_revision": 0,
            "settled_revision": 0,
            "pending": False,
            "graph": {"cells": [], "edges": []},
            "results": {
                "0": {
                    "revision": 0,
                    "status": "success",
                    "values": {"answer": 42},
                    "errors": [],
                }
            },
            "errors": [],
        },
    )

    receive(
        {
            "revision": 1,
            "input_revision": None,
            "settled_revision": None,
            "pending": False,
            "graph": {"cells": [], "edges": []},
            "results": {},
            "errors": [],
        },
    )

    assert view.state.settled_revision == 0
    assert view.state.graph == obs.NotebookGraph(cells=(), edges=())
    assert view.state.result("answer").values == {"answer": 42}


def test_view_state_moves_from_idle_through_pending_to_settled() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    view = notebook.view()
    changes: list[dict[str, object]] = []
    view.observe(changes.append, names="state")

    assert view.state == obs.types.ViewState()
    with pytest.raises(traitlets.TraitError):
        view.state = obs.types.ViewState(input_revision=9)

    view.set_trait(
        "_readback",
        {
            "revision": 1,
            "input_revision": 0,
            "settled_revision": None,
            "pending": True,
            "graph": {},
            "results": {
                "0": {
                    "revision": 0,
                    "status": "pending",
                    "values": {},
                    "errors": [],
                }
            },
            "errors": [],
        },
    )

    pending = view.state
    assert pending.input_revision == 0
    assert pending.settled_revision is None
    assert pending.pending is True
    assert pending.result("answer").status == "pending"
    assert len(changes) == 1

    view.set_trait(
        "_readback",
        {
            "revision": 2,
            "input_revision": 0,
            "settled_revision": 0,
            "pending": False,
            "graph": {"cells": [], "edges": []},
            "results": {
                "0": {
                    "revision": 0,
                    "status": "success",
                    "values": {"answer": 42},
                    "errors": [],
                }
            },
            "errors": [],
        },
    )

    settled = view.state
    assert settled.input_revision == settled.settled_revision == 0
    assert settled.pending is False
    assert settled.result("answer").values == {"answer": 42}
    assert settled.graph == obs.NotebookGraph(cells=(), edges=())
    assert len(changes) == 2


def test_view_state_exposes_structured_partial_cell_failures() -> None:
    authored = obs.js(
        "const good = 42; throw new TypeError('invalid value')", key="mixed"
    )
    notebook = obs.Notebook(authored)
    view = notebook.view("mixed")
    view.set_trait(
        "_readback",
        {
            "revision": 1,
            "input_revision": 0,
            "settled_revision": 0,
            "pending": False,
            "graph": {},
            "results": {
                "0": {
                    "revision": 0,
                    "status": "error",
                    "values": {"good": 42},
                    "errors": [
                        {
                            "name": "TypeError",
                            "message": "invalid value",
                            "phase": "evaluation",
                            "variable": "bad",
                        }
                    ],
                }
            },
            "errors": [],
        },
    )

    result = view.state.result(authored)
    assert result is view.state.result(notebook.cells["mixed"])
    assert result.status == "error"
    assert result.values == {"good": 42}
    assert result.errors == (
        obs.types.CellError(
            name="TypeError",
            message="invalid value",
            phase="evaluation",
            variable="bad",
        ),
    )
    with pytest.raises(ValueError, match="another Notebook"):
        view.state.result(
            obs.Notebook(obs.ojs("other = 1", key="mixed")).cells["mixed"]
        )
    with pytest.raises(ValueError, match="another Notebook"):
        view.state.result(
            obs.Notebook(obs.ojs("other = 1", key="other")).cells["other"]
        )


def test_view_state_exposes_structured_view_failures() -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()
    view.set_trait(
        "_readback",
        {
            "revision": 1,
            "input_revision": 0,
            "settled_revision": 0,
            "pending": False,
            "graph": {},
            "results": {},
            "errors": [
                {
                    "name": "Error",
                    "message": "Notebook session unavailable",
                    "phase": "rendering",
                }
            ],
        },
    )

    assert view.state.results == ()
    assert view.state.errors == (
        obs.types.ViewError(
            name="Error",
            message="Notebook session unavailable",
            phase="rendering",
        ),
    )


@pytest.mark.parametrize(
    "changes",
    [
        {"extra": True},
        {"pending": "yes"},
        {
            "input_revision": 0,
            "settled_revision": 0,
            "pending": True,
            "results": {
                "0": {
                    "revision": 0,
                    "status": "pending",
                    "values": {},
                    "errors": [],
                }
            },
        },
        {
            "input_revision": 0,
            "settled_revision": 0,
            "pending": False,
            "results": {
                "0": {
                    "revision": 0,
                    "status": "error",
                    "values": {},
                    "errors": [],
                }
            },
        },
    ],
)
def test_view_readback_rejects_malformed_wire_snapshots(
    changes: dict[str, object],
) -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()
    wire: dict[str, object] = {
        "revision": 1,
        "input_revision": None,
        "settled_revision": None,
        "pending": False,
        "graph": {},
        "results": {},
        "errors": [],
    }
    wire.update(changes)

    with pytest.raises(traitlets.TraitError):
        view.set_trait("_readback", wire)


def test_view_state_keeps_results_separate_by_cell_key(
    browser_value_sync: BrowserValueSync,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 1", key="first"),
        obs.ojs("answer = 2", key="second"),
    )
    view = notebook.view()

    browser_value_sync(view, {"answer": 1}, index=0)
    browser_value_sync(view, {"answer": 2}, index=1)

    assert view.state.result("first").values == {"answer": 1}
    assert view.state.result("second").values == {"answer": 2}


@pytest.mark.parametrize(
    ("diagram", "expected_direction"), [("mermaid", "LR"), ("d2", "right")]
)
def test_notebook_graph_exports_dependency_topology(
    diagram: str,
    expected_direction: str,
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("a = 1", key="alpha"),
        obs.ojs("b = a + rows.length", key="beta"),
        variables={"rows": [{"x": 1}]},
    )
    view = notebook.view()
    browser_graph_sync(
        view,
        cells=[
            browser_graph_cell("alpha", defines=["a"], output="a"),
            browser_graph_cell(
                "beta",
                defines=["b"],
                references=["a", "rows"],
                output="b",
            ),
        ],
        edges=[("alpha", "beta", "a")],
    )

    assert view.state.graph is not None
    direction, nodes, edges = (
        _mermaid_topology(view.state.graph.to_mermaid())
        if diagram == "mermaid"
        else _d2_topology(view.state.graph.to_d2())
    )

    assert direction == expected_direction
    assert nodes == {
        "alpha, defines: a",
        "beta, defines: b",
        "external: rows",
    }
    assert edges == {
        ("alpha, defines: a", "a", "beta, defines: b"),
        ("external: rows", "rows", "beta, defines: b"),
    }


def test_notebook_graph_diagram_exports_escape_labels(
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42", key='quote " cell'),
        obs.ojs("answer + row_count", key="readout"),
    )
    view = notebook.view()
    browser_graph_sync(
        view,
        cells=[
            browser_graph_cell('quote " cell', defines=['answer "1"'], output="answer"),
            browser_graph_cell(
                "readout",
                defines=["result"],
                references=['answer "1"', "row|count"],
                output="result",
            ),
        ],
        edges=[('quote " cell', "readout", 'answer "1"')],
    )

    graph = view.state.graph
    assert graph is not None
    mermaid_direction, mermaid_nodes, mermaid_edges = _mermaid_topology(
        graph.to_mermaid()
    )
    escaped_first_label = "quote #quot; cell, defines: answer #quot;1#quot;"
    escaped_target_label = "readout, defines: result"
    assert mermaid_direction == "LR"
    assert escaped_first_label in mermaid_nodes
    assert (
        escaped_first_label,
        "answer #quot;1#quot;",
        escaped_target_label,
    ) in mermaid_edges
    assert (
        "external: row#124;count",
        "row#124;count",
        escaped_target_label,
    ) in mermaid_edges

    d2_direction, d2_nodes, d2_edges = _d2_topology(graph.to_d2())
    first_label = 'quote " cell, defines: answer "1"'
    target_label = "readout, defines: result"
    assert d2_direction == "right"
    assert first_label in d2_nodes
    assert (first_label, 'answer "1"', target_label) in d2_edges
    assert ("external: row|count", "row|count", target_label) in d2_edges


_MERMAID_NODE = re.compile(r'^([A-Za-z][\w-]*)\["(.*)"\]$')
_MERMAID_EDGE = re.compile(r"^([A-Za-z][\w-]*)\s*-->\|(.*)\|\s*([A-Za-z][\w-]*)$")
_D2_NODE = re.compile(r"^([A-Za-z][\w-]*)\s*:\s*(.+)$")
_D2_EDGE = re.compile(r"^([A-Za-z][\w-]*)\s*->\s*([A-Za-z][\w-]*)\s*:\s*(.+)$")


def _mermaid_topology(
    source: str,
) -> tuple[str, set[str], set[tuple[str, str, str]]]:
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    header = lines[0].split()
    assert header[:1] == ["flowchart"]
    assert len(header) == 2

    node_labels: dict[str, str] = {}
    raw_edges: list[tuple[str, str, str]] = []
    for line in lines[1:]:
        if node := _MERMAID_NODE.fullmatch(line):
            node_labels[node.group(1)] = node.group(2)
        elif edge := _MERMAID_EDGE.fullmatch(line):
            raw_edges.append((edge.group(1), edge.group(2), edge.group(3)))
        else:
            raise AssertionError(f"Unrecognized Mermaid statement: {line}")

    edges = {
        (node_labels[source_id], label, node_labels[target_id])
        for source_id, label, target_id in raw_edges
    }
    return header[1], set(node_labels.values()), edges


def _d2_topology(
    source: str,
) -> tuple[str, set[str], set[tuple[str, str, str]]]:
    lines = [line.strip() for line in source.splitlines() if line.strip()]
    direction_key, direction = lines[0].split(":", 1)
    assert direction_key.strip() == "direction"

    node_labels: dict[str, str] = {}
    raw_edges: list[tuple[str, str, str]] = []
    for line in lines[1:]:
        if edge := _D2_EDGE.fullmatch(line):
            raw_edges.append((edge.group(1), json.loads(edge.group(3)), edge.group(2)))
        elif node := _D2_NODE.fullmatch(line):
            node_labels[node.group(1)] = json.loads(node.group(2))
        else:
            raise AssertionError(f"Unrecognized D2 statement: {line}")

    edges = {
        (node_labels[source_id], label, node_labels[target_id])
        for source_id, label, target_id in raw_edges
    }
    return direction.strip(), set(node_labels.values()), edges


def test_view_readback_rejects_invalid_graph_entries() -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()
    with pytest.raises(traitlets.TraitError, match="graph cell has an invalid shape"):
        view.set_trait(
            "_readback",
            {
                "revision": 1,
                "input_revision": None,
                "settled_revision": None,
                "pending": False,
                "graph": {
                    "cells": [
                        {
                            "id": 1,
                            "index": 0,
                            "key": "answer",
                            "mode": "ojs",
                            "defines": ["answer"],
                        }
                    ],
                    "edges": [],
                },
                "results": {},
                "errors": [],
            },
        )


def test_view_graph_resolves_a_unique_variable(
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42"),
        obs.ojs("answer + 1", key="readout"),
    )
    view = notebook.view()
    browser_graph_sync(
        view,
        cells=[
            browser_graph_cell(
                "answer-cell",
                defines=["answer"],
                output="answer",
                runtime_outputs=["answer"],
            )
        ],
    )

    with pytest.raises(KeyError, match="Unknown Observable cell key"):
        notebook.cells["answer"]
    assert view.state.graph is not None
    assert view.state.graph.cell_for_variable("answer").index == 0
    assert view.state.graph.cell_for_variable("answer").defines == ("answer",)


def test_view_graph_rejects_an_ambiguous_variable(
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42"),
        obs.ojs("answer = 43"),
    )
    view = notebook.view()
    browser_graph_sync(
        view,
        cells=[
            browser_graph_cell("first-answer", defines=["answer"]),
            browser_graph_cell("second-answer", defines=["answer"]),
        ],
    )

    with pytest.raises(KeyError, match="Ambiguous Observable variable"):
        assert view.state.graph is not None
        view.state.graph.cell_for_variable("answer")


def test_view_graph_keeps_python_keys_separate_from_ojs_variables(
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("alpha = 1", key="conflict"),
        obs.ojs("conflict = 2", key="other"),
    )
    view = notebook.view()
    browser_graph_sync(
        view,
        cells=[
            browser_graph_cell("python-name", defines=["alpha"]),
            browser_graph_cell("ojs-variable", defines=["conflict"]),
        ],
    )

    assert notebook.cells["conflict"].key == "conflict"
    assert view.state.graph is not None
    assert view.state.graph.cell_for_variable("conflict").key == "ojs-variable"
    assert view.state.graph.cell_for_variable("conflict").defines == ("conflict",)


def test_selected_view_owns_readback_independently_from_another_view(
    browser_graph_sync: BrowserGraphSync,
    browser_graph_cell: BrowserGraphCellBuilder,
    browser_value_sync: BrowserValueSync,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42", key="answer"),
        obs.ojs("double = answer * 2", key="double"),
    )
    full = notebook.view()
    selected = notebook.view("double")
    browser_graph_sync(
        selected,
        cells=[
            browser_graph_cell("answer", defines=["answer"], output="answer"),
            browser_graph_cell(
                "double",
                defines=["double"],
                references=["answer"],
                output="double",
            ),
        ],
        edges=[("answer", "double", "answer")],
    )
    browser_value_sync(selected, {"double": 84}, ["double"], index=1)

    assert selected.state.graph is not None
    assert selected.state.graph.cell_for_variable("double").key == "double"
    assert selected.state.pending is False
    assert selected.state.result("double").status == "success"
    assert selected.state.result("double").values == {"double": 84}
    assert full.state == obs.types.ViewState()


def test_closing_notebook_closes_live_views() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    first = notebook.view()
    second = notebook.view("answer")

    notebook.close()
    notebook.close()

    assert first.comm is None
    assert second.comm is None
    with pytest.raises(RuntimeError, match="closed Notebook"):
        notebook.view()


def test_closed_notebook_keeps_cell_handles_readable_and_rejects_views() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    cell = notebook.cells["answer"]
    notebook.close()

    assert cell.key == "answer"
    with pytest.raises(RuntimeError, match="closed Notebook"):
        notebook.view()


def _display_model_id(
    formatter: DisplayFormatter,
    view: obs.NotebookView,
) -> str:
    data, _metadata = formatter.format(view)
    widget_view = data["application/vnd.jupyter.widget-view+json"]
    assert isinstance(widget_view, dict)
    model_id = widget_view["model_id"]
    assert isinstance(model_id, str)
    return model_id


@pytest.mark.parametrize("index", ["00", "٠", "1"])
def test_view_readback_requires_canonical_selected_indexes(index: str) -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()
    previous = view.state
    with pytest.raises(traitlets.TraitError):
        view.set_trait(
            "_readback",
            {
                "revision": 1,
                "input_revision": 0,
                "settled_revision": 0,
                "pending": False,
                "graph": {},
                "results": {
                    index: {
                        "revision": 0,
                        "status": "success",
                        "values": {"answer": 42},
                        "errors": [],
                    }
                },
                "errors": [],
            },
        )
    assert view.state is previous


@pytest.mark.parametrize("tag_name_value", ["summary", "bigint"])
def test_view_readback_rejects_invalid_values_before_consuming_revision(
    tag_name_value: str,
) -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()
    previous = view.state
    wire: dict[str, Any] = {
        "revision": 1,
        "input_revision": 0,
        "settled_revision": 0,
        "pending": False,
        "graph": {},
        "results": {
            "0": {
                "revision": 0,
                "status": "success",
                "values": {
                    "__observablejs_type__": tag_name_value,
                    "answer": {"__observablejs_type__": "bigint", "value": "invalid"},
                },
                "errors": [],
            }
        },
        "errors": [],
    }
    with pytest.raises(traitlets.TraitError, match="serialized value"):
        view.set_state({"_readback": wire})
    assert view.state is previous

    wire["results"]["0"]["values"]["answer"]["value"] = "9007199254740993"
    view.set_state({"_readback": wire})
    assert view.state.result("answer").values["answer"] == 9007199254740993

    assert view.state.result("answer").values["__observablejs_type__"] == tag_name_value


def test_closed_view_preserves_its_last_state(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()
    browser_value_sync(view, {"answer": 42})
    previous = view.state
    view.close()

    browser_value_sync(view, {"answer": 43})

    assert view.state is previous
