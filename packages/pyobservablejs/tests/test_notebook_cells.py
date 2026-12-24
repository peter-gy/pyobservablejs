from __future__ import annotations

import json
import re
from typing import Any, cast

import observablejs as obs
import pytest
import traitlets
from helpers import (
    BrowserValueSync,
    ScriptTags,
    notebook_session,
    readback_state,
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
            notebook.render_png(scale=scale)


def test_cell_defaults_to_observable_js_and_dedents(script_tags: ScriptTags) -> None:
    item = obs.ojs(
        """
        answer = 42
        """
    )

    scripts = script_tags(obs.Notebook(item).to_html())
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

    with pytest.raises(KeyError, match="Unknown cell key"):
        notebook.cells["missing"]
    assert notebook.cells[0] is notebook.cells["first"]
    with pytest.raises(KeyError, match="Did you mean 'first'"):
        notebook.cells["frst"]
    for selector in (None, 1.5):
        with pytest.raises(TypeError, match="indices must be integers or slices"):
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
            with pytest.raises(KeyError, match="Unknown cell key"):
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

    default_view = notebook.view()
    view = notebook.view(capture_state=False)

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
    with pytest.raises(TypeError, match="unexpected keyword argument 'unknown'"):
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
    with pytest.raises(KeyError, match="Unknown cell key"):
        notebook.view("missing")
    with pytest.raises(ValueError, match="require a key"):
        notebook.view(obs.ojs("anonymous = 1"))
    for selection in (0, True, ["answer"], {"answer"}):
        with pytest.raises(TypeError, match="cell selector"):
            cast(Any, notebook.view)(selection)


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


def test_graph_connects_cells_through_their_variables() -> None:
    with obs.Notebook(
        obs.ojs("a = 1", key="a"),
        obs.ojs("viewof b = Inputs.range([0, a])", key="b"),
        obs.ojs("b + rows.length"),
        variables={"rows": [{"x": 1}]},
    ) as notebook:
        a, b, total = notebook.cells
        graph = notebook.graph
        assert notebook.graph is graph
        assert graph.cells == (a, b, total)
        assert graph.defines == ("a", "b")
        assert graph.references == ("Inputs", "a", "b", "rows")
        assert graph.external_references == ("Inputs", "rows")
        assert [(edge.source, edge.target, edge.variable) for edge in graph.edges] == [
            (a, b, "a"),
            (b, total, "b"),
        ]
        assert (total.upstream(), total.upstream(transitive=False)) == ((a, b), (b,))


def test_view_graph_covers_the_cells_that_the_view_evaluates() -> None:
    with obs.Notebook(
        obs.ojs("a = 1", key="a"),
        obs.ojs("b = a + 1", key="b"),
        obs.ojs("c = 3", key="c"),
    ) as notebook:
        view = notebook.view("b")
        assert view.graph is None
        a, b, _ = notebook.graph.cells
        assert view.graph is not None
        assert view.graph.cells == (a, b)
        assert view.graph.defines == ("a", "b")
        assert list(view.data) == ["a", "b"]


def test_view_readback_ignores_an_older_snapshot() -> None:
    view = obs.Notebook(obs.ojs("answer = 42", key="answer")).view()

    def receive(wire: dict[str, Any]) -> None:
        view.set_state(readback_state(wire))

    receive(
        {
            "revision": 2,
            "input_revision": 0,
            "settled_revision": 0,
            "pending": False,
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
            "results": {},
            "errors": [],
        },
    )

    assert view.state.settled_revision == 0
    assert view.state.result("answer").values == {"answer": 42}


def _evaluated(revision: int, **values: object) -> dict[str, Any]:
    return {
        "revision": revision,
        "input_revision": revision,
        "settled_revision": revision,
        "pending": False,
        "results": {
            str(index): {
                "revision": revision,
                "status": "success",
                "values": {name: value},
                "errors": [],
            }
            for index, (name, value) in enumerate(values.items())
        },
        "errors": [],
    }


@pytest.fixture
def two_cells(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[obs.NotebookView, list[dict[str, Any]]]:
    view = obs.Notebook(obs.js("const a = 1;"), obs.js("const b = 2;")).view()
    requests: list[dict[str, Any]] = []
    monkeypatch.setattr(view, "send", requests.append)
    return view, requests


def test_view_state_keeps_cells_that_a_message_leaves_out(
    two_cells: tuple[obs.NotebookView, list[dict[str, Any]]],
) -> None:
    view, requests = two_cells
    view.set_state(readback_state(_evaluated(1, a=1, b=2)))
    first = view.state.results[0]

    message = readback_state(_evaluated(2, a=1, b=3))
    del message["_result_0"]
    message["_readback"]["results"]["0"] = 1
    view.set_state(message)

    assert view.state.values == {"a": 1, "b": 3}
    assert view.state.results[0] is first
    assert requests == []


def test_view_asks_for_the_results_of_a_rejected_message(
    two_cells: tuple[obs.NotebookView, list[dict[str, Any]]],
) -> None:
    view, requests = two_cells
    invalid = {"__observablejs_type__": "bigint", "value": "invalid"}
    with pytest.raises(obs.errors.ProtocolError):
        view.set_state(readback_state(_evaluated(1, a=invalid, b=2)))

    message = readback_state(_evaluated(2, a=1, b=2))
    del message["_result_1"]
    message["_readback"]["results"]["1"] = 1
    view.set_state(message)

    assert view.state == obs.types.ViewState()
    assert [(r["type"], r["publisher"]) for r in requests] == [("resend", "tab")]
    view.set_state(readback_state(_evaluated(3, a=1, b=2)))
    assert view.state.values == {"a": 1, "b": 2}


def test_view_state_follows_the_tab_that_published_last(
    two_cells: tuple[obs.NotebookView, list[dict[str, Any]]],
) -> None:
    view, requests = two_cells
    view.set_state(readback_state(_evaluated(1, a=1, b=2), publisher="first"))
    view.set_state(readback_state(_evaluated(5, a=10, b=20), publisher="second"))
    assert view.state.values == {"a": 10, "b": 20}

    # The first tab sends the one cell that changed since its own last message.
    message = readback_state(_evaluated(2, a=1, b=3), publisher="first")
    del message["_result_0"]
    message["_readback"]["results"]["0"] = 1
    view.set_state(message)
    assert view.state.values == {"a": 10, "b": 20}
    assert [r["publisher"] for r in requests] == ["first"]

    view.set_state(readback_state(_evaluated(3, a=1, b=3), publisher="first"))
    assert view.state.values == {"a": 1, "b": 3}


def test_view_state_moves_from_idle_through_pending_to_settled() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    view = notebook.view()
    changes: list[dict[str, object]] = []
    view.observe(changes.append, names="state")

    assert view.state == obs.types.ViewState()
    with pytest.raises(traitlets.TraitError):
        view.state = obs.types.ViewState(input_revision=9)

    view.set_state(
        readback_state(
            {
                "revision": 1,
                "input_revision": 0,
                "settled_revision": None,
                "pending": True,
                "results": {
                    "0": {
                        "revision": 0,
                        "status": "pending",
                        "values": {},
                        "errors": [],
                    }
                },
                "errors": [],
            }
        )
    )

    pending = view.state
    assert pending.input_revision == 0
    assert pending.settled_revision is None
    assert pending.pending is True
    assert not pending.settled
    assert pending.values == {}
    assert pending.result("answer").status == "pending"
    assert len(changes) == 1

    view.set_state(
        readback_state(
            {
                "revision": 2,
                "input_revision": 0,
                "settled_revision": 0,
                "pending": False,
                "results": {
                    "0": {
                        "revision": 0,
                        "status": "success",
                        "values": {"answer": 42},
                        "errors": [],
                    }
                },
                "errors": [],
            }
        )
    )

    settled = view.state
    assert settled.input_revision == settled.settled_revision == 0
    assert settled.pending is False
    assert settled.result("answer").values == {"answer": 42}
    assert settled.settled
    assert settled.values == {"answer": 42}
    assert len(changes) == 2


def test_view_state_exposes_structured_partial_cell_failures() -> None:
    authored = obs.js(
        "const good = 42; throw new TypeError('invalid value')", key="mixed"
    )
    notebook = obs.Notebook(authored)
    view = notebook.view("mixed")
    view.set_state(
        readback_state(
            {
                "revision": 1,
                "input_revision": 0,
                "settled_revision": 0,
                "pending": False,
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
            }
        )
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
    view.set_state(
        readback_state(
            {
                "revision": 1,
                "input_revision": 0,
                "settled_revision": 0,
                "pending": False,
                "results": {},
                "errors": [
                    {
                        "name": "Error",
                        "message": "Notebook session unavailable",
                        "phase": "rendering",
                    }
                ],
            }
        )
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
        "results": {},
        "errors": [],
    }
    wire.update(changes)

    with pytest.raises(traitlets.TraitError):
        view.set_state(readback_state(wire))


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
    with pytest.raises(KeyError, match="Unknown cell key"):
        view.state.result("third")


@pytest.mark.parametrize(
    ("diagram", "expected_direction"), [("mermaid", "LR"), ("d2", "right")]
)
def test_graph_exports_dependency_topology(
    diagram: str, expected_direction: str
) -> None:
    with obs.Notebook(
        obs.ojs("a = 1", key="alpha"),
        obs.ojs("b = a + rows.length", key="beta"),
        variables={"rows": [{"x": 1}]},
    ) as notebook:
        direction, nodes, edges = (
            _mermaid_topology(notebook.graph.to_mermaid())
            if diagram == "mermaid"
            else _d2_topology(notebook.graph.to_d2())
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


def test_graph_diagram_exports_escape_labels() -> None:
    with obs.Notebook(
        obs.ojs("answer = 42", key='quote " cell'),
        obs.ojs("result = answer", key="row|count"),
    ) as notebook:
        _, mermaid_nodes, mermaid_edges = _mermaid_topology(notebook.graph.to_mermaid())
        _, d2_nodes, d2_edges = _d2_topology(notebook.graph.to_d2())

    mermaid = (
        "quote #quot; cell, defines: answer",
        "row#124;count, defines: result",
    )
    assert mermaid_nodes == set(mermaid)
    assert mermaid_edges == {(mermaid[0], "answer", mermaid[1])}
    d2 = 'quote " cell, defines: answer', "row|count, defines: result"
    assert d2_nodes == set(d2)
    assert d2_edges == {(d2[0], "answer", d2[1])}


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


def test_selected_view_owns_readback_independently_from_another_view(
    browser_value_sync: BrowserValueSync,
) -> None:
    notebook = obs.Notebook(
        obs.ojs("answer = 42", key="answer"),
        obs.ojs("double = answer * 2", key="double"),
    )
    full = notebook.view()
    selected = notebook.view("double")
    browser_value_sync(selected, {"double": 84}, ["double"], index=1)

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
    with pytest.raises(RuntimeError, match="Notebook is closed"):
        notebook.view()


def test_closed_notebook_keeps_cell_handles_readable_and_rejects_views() -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42", key="answer"))
    cell = notebook.cells["answer"]
    notebook.close()

    assert cell.key == "answer"
    with pytest.raises(RuntimeError, match="Notebook is closed"):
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
        view.set_state(
            readback_state(
                {
                    "revision": 1,
                    "input_revision": 0,
                    "settled_revision": 0,
                    "pending": False,
                    "results": {
                        index: {
                            "revision": 0,
                            "status": "success",
                            "values": {"answer": 42},
                            "errors": [],
                        }
                    },
                    "errors": [],
                }
            )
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
        view.set_state(readback_state(wire))
    assert view.state is previous

    wire["results"]["0"]["values"]["answer"]["value"] = "9007199254740993"
    view.set_state(readback_state(wire))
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
