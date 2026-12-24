from __future__ import annotations

import datetime as dt
from typing import Any, cast

import numpy as np
import observablejs as obs
import pandas as pd
import polars as pl
import pyarrow as pa
import pytest
import traitlets
from helpers import (
    BrowserValueSync,
    notebook_session,
    wire_update,
    wire_variables,
)


def test_python_variables_serialize_to_frontend_state() -> None:
    widget = obs.Notebook(
        obs.ojs("py_answer + rows.length"),
        variables={
            "py_answer": 42,
            "rows": [{"date": dt.date(2026, 5, 23), "value": float("nan")}],
            "raw": b"abc",
            "span": range(3),
        },
    )

    wire = wire_variables(widget)
    assert cast(Any, widget.variables["rows"])[0]["date"] == dt.date(2026, 5, 23)
    assert wire["py_answer"] == 42
    assert wire["rows"][0]["date"] == {
        "__observablejs_type__": "datetime",
        "value": "2026-05-23",
    }
    assert wire["rows"][0]["value"] == {
        "__observablejs_type__": "number",
        "value": "NaN",
    }
    assert wire["raw"] == {
        "__observablejs_type__": "bytes",
        "value": "YWJj",
    }
    assert wire["span"] == [0, 1, 2]


def test_initial_variable_iterators_materialize_for_python_and_frontend() -> None:
    notebook = obs.Notebook(variables={"rows": (item for item in [1, 2])})

    assert notebook.variables == {"rows": (1, 2)}
    assert wire_variables(notebook) == {"rows": [1, 2]}


def test_notebook_state_is_detached_and_recursively_read_only() -> None:
    source = {
        "config": {"rows": [{"x": 1}]},
        "raw": bytearray(b"abc"),
    }
    theme: obs.types.ThemePair = {"light": "air", "dark": "ink"}
    file_spec: obs.types.FileSpec = {
        "url": "https://example.test/data.csv",
        "mimeType": "text/csv",
    }
    notebook = obs.Notebook(
        variables=source,
        theme=theme,
        files={"data.csv": file_spec},
    )
    snapshot = notebook.state

    source["config"]["rows"][0]["x"] = 9
    source["raw"].extend(b"def")
    theme["light"] = "coffee"
    file_spec["url"] = "https://example.test/changed.csv"

    assert notebook.state is snapshot
    assert notebook.variables == {
        "config": {"rows": ({"x": 1},)},
        "raw": b"abc",
    }
    assert notebook.theme == {"light": "air", "dark": "ink"}
    assert notebook.state.files["data.csv"]["url"] == ("https://example.test/data.csv")
    mutable_variables = cast(Any, notebook.state.variables)
    mutable_attachments = cast(Any, notebook.state.files)
    with pytest.raises(TypeError):
        mutable_variables["new"] = 1
    with pytest.raises(TypeError):
        mutable_variables["config"]["rows"][0]["x"] = 2
    with pytest.raises(AttributeError):
        mutable_variables["config"]["rows"].append({"x": 2})
    with pytest.raises(TypeError):
        mutable_attachments["data.csv"]["url"] = "changed"
    with pytest.raises(traitlets.TraitError):
        notebook.state = obs.types.NotebookState({}, {}, "air")


def test_variable_patches_and_theme_changes_preserve_detached_snapshots() -> None:
    rows = [{"value": 1}]
    notebook = obs.Notebook(variables={"rows": rows, "gain": 0})
    initial = notebook.state
    notebook.variables.update({"gain": 2})
    patched = notebook.state
    rows[0]["value"] = 9
    notebook.theme = "ink"
    themed = notebook.state
    assert initial.variables == {"rows": ({"value": 1},), "gain": 0}
    assert patched.variables == {"rows": ({"value": 1},), "gain": 2}
    assert themed.variables == {"rows": ({"value": 1},), "gain": 2}
    assert (initial.theme, patched.theme, themed.theme) == (None, None, "ink")
    notebook.variables.update({"rows": rows})
    rows.append({"value": 10})
    assert notebook.variables["rows"] == ({"value": 9},)
    del notebook.variables["gain"]
    assert notebook.variables == {"rows": ({"value": 9},)}
    notebook.variables = {"rows": rows}
    assert notebook.variables == {"rows": ({"value": 9}, {"value": 10})}
    assert themed.variables["rows"] == ({"value": 1},)
    notebook.close()


def test_a_theme_change_leaves_the_definition_alone(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = obs.Notebook(obs.ojs("answer = 42"))
    messages: list[dict[str, Any]] = []
    session = notebook_session(notebook)
    monkeypatch.setattr(session.comm, "send", lambda data, **_: messages.append(data))
    theme: obs.types.ThemePair = {"light": "air", "dark": "ink"}
    notebook.theme = theme
    assert notebook.theme == {"light": "air", "dark": "ink"}
    assert [message["state"] for message in messages] == [
        {"theme": {"light": "air", "dark": "ink"}}
    ]
    assert '<notebook theme="light-dark(air, ink)">' in notebook.to_html()
    notebook.theme = None
    assert messages[-1]["state"] == {"theme": None}
    assert "<notebook>" in notebook.to_html()
    notebook.close()


def test_notebook_state_emits_once_per_effective_mutation() -> None:
    notebook = obs.Notebook(variables={"gain": 5})
    changes: list[Any] = []
    notebook.observe(changes.append, names="state")

    notebook.variables.update({"gain": 5})
    assert changes == []

    notebook.variables.update({"gain": 7})
    assert len(changes) == 1
    assert changes[-1]["new"].variables == {"gain": 7}

    notebook.variables = {"gain": 7}
    assert len(changes) == 1

    notebook.variables = {"rows": [{"x": 1}]}
    assert len(changes) == 2
    assert changes[-1]["new"].variables == {"rows": ({"x": 1},)}

    del notebook.variables["rows"]
    assert len(changes) == 3
    assert changes[-1]["new"].variables == {}

    notebook.theme = "ink"
    assert len(changes) == 4
    assert changes[-1]["new"].theme == "ink"

    notebook.theme = "ink"
    assert len(changes) == 4


def test_variables_behave_as_a_mutable_mapping() -> None:
    notebook = obs.Notebook(variables={"gain": 1})
    variables = notebook.variables
    updates: list[Any] = []
    session = notebook_session(notebook)
    session.observe(
        lambda change: updates.append(change["new"]), names="_variable_update"
    )

    variables.update({"gain": 2}, rate=0.5, rows=[1])
    variables["rate"] = 0.75
    assert [(update["kind"], update["names"]) for update in updates] == [
        ("set", ["gain", "rate", "rows"]),
        ("set", ["rate"]),
    ]
    assert wire_variables(notebook) == {"gain": 2, "rate": 0.75, "rows": [1]}
    assert variables == {"gain": 2, "rate": 0.75, "rows": (1,)}
    assert (list(variables), len(variables)) == (["gain", "rate", "rows"], 3)
    assert variables.pop("rows") == (1,)
    assert variables.get("rows") is None
    with pytest.raises(KeyError, match="Did you mean 'gain'"):
        variables["gian"]
    with pytest.raises(KeyError, match="Unknown Python variable"):
        del variables["missing"]
    variables.clear()
    assert notebook.variables == {}
    assert notebook.variables is variables


def test_with_variables_accepts_a_mapping_and_names() -> None:
    notebook = obs.Notebook(variables={"gain": 1, "rate": 2})
    bound = notebook.with_variables({"gain": 3}, rows=[1])
    assert bound.variables == {"gain": 3, "rate": 2, "rows": (1,)}
    assert notebook.variables == {"gain": 1, "rate": 2}


def test_variable_update_materializes_nested_iterators_once() -> None:
    notebook = obs.Notebook(variables={"keep": "unchanged"})
    rows = ({"x": item} for item in [1, 2])

    notebook.variables.update({"payload": {"rows": rows}})

    payload = {"rows": [{"x": 1}, {"x": 2}]}
    assert notebook.variables["payload"] == {"rows": ({"x": 1}, {"x": 2})}
    assert wire_variables(notebook) == {
        "keep": "unchanged",
        "payload": payload,
    }
    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "set",
        "values": {"payload": payload},
    }


def test_variable_replacement_exposes_browser_normalized_snapshot() -> None:
    notebook = obs.Notebook()
    when = dt.date(2026, 7, 11)

    notebook.variables = {
        "rows": (item for item in [1, 2]),
        "when": when,
        "raw": b"abc",
    }

    expected_wire = {
        "rows": [1, 2],
        "when": {
            "__observablejs_type__": "datetime",
            "value": "2026-07-11",
        },
        "raw": {"__observablejs_type__": "bytes", "value": "YWJj"},
    }
    assert notebook.variables == {
        "rows": (1, 2),
        "when": when,
        "raw": b"abc",
    }
    assert wire_variables(notebook) == expected_wire
    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "replace",
        "values": expected_wire,
    }


def test_python_ints_serialize_as_bigints_after_js_safe_integer_boundary() -> None:
    widget = obs.Notebook(
        variables={
            "safe": 2**53 - 1,
            "huge": 2**53,
            "negative": -(2**53),
        }
    )

    wire = wire_variables(widget)
    assert wire["safe"] == 9007199254740991
    assert wire["huge"] == {
        "__observablejs_type__": "bigint",
        "value": "9007199254740992",
    }
    assert wire["negative"] == {
        "__observablejs_type__": "bigint",
        "value": "-9007199254740992",
    }


def test_variables_update_serializes_merged_frontend_state() -> None:
    widget = obs.Notebook(variables={"py_value": 7})

    widget.variables.update({"other": dt.date(2026, 5, 25), "py_value": 8})

    assert widget.variables == {
        "py_value": 8,
        "other": dt.date(2026, 5, 25),
    }
    assert wire_variables(widget) == {
        "py_value": 8,
        "other": {
            "__observablejs_type__": "datetime",
            "value": "2026-05-25",
        },
    }


def test_variable_update_emits_frontend_protocol_packet() -> None:
    widget = obs.Notebook(variables={"gain": 5})

    widget.variables.update({"gain": 7})

    set_update = wire_update(widget)
    assert widget.variables == {"gain": 7}
    assert set_update["kind"] == "set"
    assert set_update["values"] == {"gain": 7}

    widget.variables = {"rows": [{"x": 2}]}

    replace_update = wire_update(widget)
    assert widget.variables == {"rows": ({"x": 2},)}
    assert replace_update["kind"] == "replace"
    assert replace_update["values"] == {"rows": [{"x": 2}]}
    assert replace_update["seq"] > set_update["seq"]

    del widget.variables["rows"]

    reset_update = wire_update(widget)
    assert widget.variables == {}
    assert reset_update["kind"] == "replace"
    assert reset_update["values"] == {}
    assert reset_update["seq"] > replace_update["seq"]


def test_python_ownership_update_syncs_coherent_frontend_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = obs.Notebook(variables={"gain": 5, "other": 1})
    session = notebook_session(notebook)
    session.set_state({"_view_values": {"gain": 4, "browser": 2}})
    sent_states: list[dict[str, Any]] = []

    def capture_state(key: Any = None) -> None:
        if state := session.get_state(key=key):
            sent_states.append(state)

    monkeypatch.setattr(session, "send_state", capture_state)

    notebook.variables.update({"gain": 7})

    assert sent_states == [
        {"_variable:gain": 7},
        {
            "_variable_update": {"seq": 1, "kind": "set", "names": ["gain"]},
            "_view_values": {"browser": 2},
        },
    ]


def test_python_ownership_replacement_syncs_coherent_frontend_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = obs.Notebook(variables={"old": 1, "keep": 2})
    session = notebook_session(notebook)
    session.set_state({"_view_values": {"old": 10, "new": 30, "browser": 2}})
    sent_states: list[dict[str, Any]] = []

    def capture_state(key: Any = None) -> None:
        if state := session.get_state(key=key):
            sent_states.append(state)

    monkeypatch.setattr(session, "send_state", capture_state)

    notebook.variables = {"keep": 2, "new": 3}

    assert sent_states == [
        {"_variable:old": None, "_variable:new": 3},
        {
            "_variable_names": ["keep", "new"],
            "_variable_update": {"seq": 1, "kind": "replace", "names": ["keep", "new"]},
            "_view_values": {"browser": 2},
        },
    ]


def test_identical_variable_mutations_are_protocol_noops() -> None:
    notebook = obs.Notebook(variables={"gain": 5, "rows": [{"x": 1}]})
    updates: list[dict[str, object]] = []
    notebook_session(notebook).observe(
        lambda change: updates.append(change["new"]),
        names="_variable_update",
    )

    notebook.variables.update({"gain": 5.0})
    notebook.variables = {"gain": 5.0, "rows": [{"x": 1.0}]}

    assert notebook.variables == {"gain": 5, "rows": ({"x": 1},)}
    assert wire_update(notebook) == {}
    assert updates == []


def test_identical_python_update_preserves_browser_owned_view_state() -> None:
    notebook = obs.Notebook(variables={"z": 100})
    notebook_session(notebook).set_state({"_view_values": {"x": 8}})
    updates: list[dict[str, object]] = []
    notebook_session(notebook).observe(
        lambda change: updates.append(change["new"]),
        names="_variable_update",
    )

    notebook.variables.update({"z": 100})

    assert notebook_session(notebook).get_state(["_view_values"])["_view_values"] == {
        "x": 8
    }
    assert wire_update(notebook) == {}
    assert updates == []


def test_same_wire_update_reasserts_python_ownership_without_active_views() -> None:
    notebook = obs.Notebook(variables={"x": 7, "z": 100})
    notebook_session(notebook).set_state({"_view_values": {"x": 8, "unrelated": 3}})

    notebook.variables.update({"x": 7, "z": 100})

    update = wire_update(notebook)
    assert update == {"seq": 1, "kind": "set", "values": {"x": 7}}
    assert notebook_session(notebook).get_state(["_view_values"])["_view_values"] == {
        "unrelated": 3
    }

    notebook.variables.update({"z": 100})

    assert wire_update(notebook) == update


def test_same_wire_replace_reasserts_python_ownership() -> None:
    variables = {"x": 7, "z": 100}
    notebook = obs.Notebook(variables=variables)
    notebook_session(notebook).set_state({"_view_values": {"x": 8, "unrelated": 3}})

    notebook.variables = variables

    update = wire_update(notebook)
    assert update == {"seq": 1, "kind": "replace", "values": variables}
    assert notebook_session(notebook).get_state(["_view_values"])["_view_values"] == {
        "unrelated": 3
    }

    notebook.variables = variables

    assert wire_update(notebook) == update


def test_deletion_clears_shared_values_of_released_python_names() -> None:
    notebook = obs.Notebook(variables={"x": 7, "z": 100})
    notebook_session(notebook).set_state(
        {"_view_values": {"x": 8, "z": 101, "unrelated": 3}}
    )

    del notebook.variables["x"]

    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "replace",
        "values": {"z": 100},
    }
    assert notebook_session(notebook).get_state(["_view_values"])["_view_values"] == {
        "unrelated": 3
    }


def test_variable_patch_distinguishes_signed_zero() -> None:
    notebook = obs.Notebook(variables={"gain": -0.0})

    notebook.variables.update({"gain": 0.0})

    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "set",
        "values": {"gain": 0.0},
    }


def test_variable_patch_distinguishes_booleans_from_numbers() -> None:
    notebook = obs.Notebook(
        variables={
            "scalar": 1,
            "nested": {"values": [0, {"flag": True}]},
        }
    )

    notebook.variables.update(
        {"scalar": True, "nested": {"values": [False, {"flag": 1}]}}
    )

    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "set",
        "values": {
            "scalar": True,
            "nested": {"values": [False, {"flag": 1}]},
        },
    }


def test_variable_replacement_distinguishes_booleans_from_numbers() -> None:
    notebook = obs.Notebook(
        variables={
            "scalar": False,
            "nested": {"values": [True, {"count": 0}]},
        }
    )

    notebook.variables = {
        "scalar": 0,
        "nested": {"values": [1, {"count": False}]},
    }

    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "replace",
        "values": {
            "scalar": 0,
            "nested": {"values": [1, {"count": False}]},
        },
    }


def test_variable_patch_sends_changed_names() -> None:
    notebook = obs.Notebook(variables={"gain": 5, "color": "blue"})

    notebook.variables.update({"gain": 5, "color": "red"})

    assert wire_update(notebook) == {
        "seq": 1,
        "kind": "set",
        "values": {"color": "red"},
    }


@pytest.mark.parametrize("name", ["invalidation", "visibility", "sql"])
def test_python_variables_reserve_runtime_core_names(name: str) -> None:
    message = f"Reserved Observable runtime name: {name!r}"

    with pytest.raises(ValueError, match=message):
        obs.Notebook(variables={name: "shadowed"})


def test_notebook_kit_variables_can_use_classic_runtime_names() -> None:
    notebook = obs.Notebook(variables={"require": "python require"})

    assert notebook.variables == {"require": "python require"}


@pytest.mark.parametrize("name", ["__query", "require", "resolve"])
def test_observablehq_variables_reserve_classic_runtime_names(name: str) -> None:
    message = f"Reserved Observable runtime name: {name!r}"

    with pytest.raises(ValueError, match=message):
        obs.Notebook.from_observablehq_document(
            {"nodes": []}, variables={name: "shadowed"}
        )


def test_observablehq_variable_mutations_reserve_classic_runtime_names() -> None:
    notebook = obs.Notebook.from_observablehq_document({"nodes": []})
    message = "Reserved Observable runtime name: 'require'"

    with pytest.raises(ValueError, match=message):
        notebook.variables.update({"require": "shadowed"})
    with pytest.raises(ValueError, match=message):
        notebook.variables = {"require": "shadowed"}

    assert notebook.variables == {}


@pytest.mark.parametrize(
    ("name", "message"),
    [
        ("not-valid", "Invalid Observable variable name"),
        (7, "Invalid Observable variable name"),
        ("invalidation", "Reserved Observable runtime name"),
    ],
)
def test_assignment_validates_variable_names(name: Any, message: str) -> None:
    notebook = obs.Notebook(variables={"gain": 5})

    with pytest.raises(ValueError, match=message):
        notebook.variables[name] = 1

    assert notebook.variables == {"gain": 5}
    assert wire_update(notebook) == {}


def test_closed_notebook_rejects_variable_mutations() -> None:
    notebook = obs.Notebook(variables={"gain": 5})
    notebook.close()

    with pytest.raises(RuntimeError, match="Notebook is closed"):
        notebook.variables.update({"gain": 7})
    with pytest.raises(RuntimeError, match="Notebook is closed"):
        notebook.variables = {"color": "red"}
    with pytest.raises(RuntimeError, match="Notebook is closed"):
        del notebook.variables["gain"]

    assert notebook.variables == {"gain": 5}


def test_closed_view_leaves_its_notebook_session_mutable() -> None:
    notebook = obs.Notebook(variables={"gain": 5})
    view = notebook.view()

    view.close()
    view.close()

    notebook.variables.update({"gain": 6})
    assert view.notebook is notebook
    assert notebook.variables == {"gain": 6}


def test_browser_values_decode_to_python_values(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("value", key="readback")).view("readback")

    browser_value_sync(
        view,
        {
            "when": {
                "__observablejs_type__": "datetime",
                "value": "2026-05-25T10:00:00.000Z",
            },
            "raw": {"__observablejs_type__": "arraybuffer", "value": "YWJj"},
        },
    )

    values = view.state.result("readback").values
    assert values["when"] == dt.datetime(2026, 5, 25, 10, tzinfo=dt.UTC)
    assert values["raw"] == b"abc"


def test_browser_bigint_values_decode_to_python_int(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("value", key="readback")).view("readback")

    browser_value_sync(
        view,
        {
            "huge": {
                "__observablejs_type__": "bigint",
                "value": "9007199254740993",
            }
        },
    )

    assert view.state.result("readback").values["huge"] == 9007199254740993


def test_browser_error_values_remain_successful_structured_data(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("new Error('invalid value')", key="readback")).view(
        "readback"
    )

    browser_value_sync(
        view,
        {
            "readback": {
                "__observablejs_type__": "error",
                "name": "TypeError",
                "message": "invalid value",
            }
        },
    )

    result = view.state.result("readback")
    assert result.status == "success"
    assert result.errors == ()
    assert result.values["readback"] == obs.types.BrowserErrorValue(
        name="TypeError",
        message="invalid value",
    )


def test_browser_summary_values_decode_to_python_string(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("value", key="readback")).view("readback")

    browser_value_sync(
        view,
        {
            "when": {
                "__observablejs_type__": "summary",
                "value": "Invalid Date",
            }
        },
    )

    assert view.state.result("readback").values["when"] == "Invalid Date"


def test_browser_values_with_wire_type_key_decode_as_user_objects(
    browser_value_sync: BrowserValueSync,
) -> None:
    view = obs.Notebook(obs.ojs("value", key="readback")).view("readback")

    browser_value_sync(
        view,
        {
            "row": {
                "__observablejs_type__": "object",
                "value": {
                    "__observablejs_type__": "datetime",
                    "value": "not a date",
                    "other": 1,
                },
            }
        },
    )

    assert view.state.result("readback").values["row"] == {
        "__observablejs_type__": "datetime",
        "value": "not a date",
        "other": 1,
    }


def test_invalid_python_var_name_raises() -> None:
    with pytest.raises(ValueError, match="Invalid Observable variable name"):
        obs.Notebook(variables={"not-valid": 1})


def test_python_variables_with_wire_type_key_serialize_as_user_objects() -> None:
    widget = obs.Notebook(
        variables={"row": {"__observablejs_type__": "not-a-wire-tag", "value": 1}}
    )

    assert wire_variables(widget)["row"] == {
        "__observablejs_type__": "object",
        "value": {"__observablejs_type__": "not-a-wire-tag", "value": 1},
    }


def _frame(library: str, data: dict[str, list[Any]]) -> Any:
    if library == "pandas":
        return pd.DataFrame(
            {name: pd.Series(values, dtype=object) for name, values in data.items()}
        )
    return pl.DataFrame(data) if library == "polars" else pa.table(data)


@pytest.mark.parametrize("library", ["polars", "pandas", "pyarrow"])
def test_data_frames_travel_by_column_and_read_as_rows(library: str) -> None:
    day = dt.date(2024, 3, 1)
    data: dict[str, list[Any]] = {
        "id": [1, None],
        "ratio": [0.5, float("inf")],
        "large": [2**60, 3],
        "text": ["a", None],
        "day": [day, None],
        "tags": [["x"], []],
    }
    notebook = obs.Notebook(variables={"rows": _frame(library, data)})

    assert wire_variables(notebook)["rows"] == {
        "__observablejs_type__": "table",
        "length": 2,
        "columns": [
            {"name": "id", "type": "json", "values": [1, None]},
            {
                "name": "ratio",
                "type": "tagged",
                "values": [
                    0.5,
                    {"__observablejs_type__": "number", "value": "Infinity"},
                ],
            },
            {
                "name": "large",
                "type": "tagged",
                "values": [{"__observablejs_type__": "bigint", "value": str(2**60)}, 3],
            },
            {"name": "text", "type": "json", "values": ["a", None]},
            {"name": "day", "type": "datetime", "values": ["2024-03-01", None]},
            {"name": "tags", "type": "tagged", "values": [["x"], []]},
        ],
    }
    assert notebook.variables["rows"] == (
        {
            "id": 1,
            "ratio": 0.5,
            "large": 2**60,
            "text": "a",
            "day": day,
            "tags": ("x",),
        },
        {
            "id": None,
            "ratio": float("inf"),
            "large": 3,
            "text": None,
            "day": None,
            "tags": (),
        },
    )


def test_nullable_pandas_columns_send_null_for_missing_values() -> None:
    frame = pd.DataFrame(
        {"n": [1, None], "flag": [True, None], "text": ["a", None]}
    ).convert_dtypes()
    notebook = obs.Notebook(variables={"rows": frame, "n": frame["n"]})
    assert notebook.variables["rows"] == (
        {"n": 1, "flag": True, "text": "a"},
        {"n": None, "flag": None, "text": None},
    )
    assert notebook.variables["n"] == (1, None)


def test_data_frames_reach_javascript_as_plain_rows() -> None:
    rows = pl.DataFrame(
        {"id": [1, 2], "day": [dt.date(2024, 3, 1), None], "__proto__": ["a", "b"]}
    )
    with obs.Notebook(
        obs.js(
            """
            const shape = {
              array: Array.isArray(rows),
              keys: Object.keys(rows[0]),
              dates: rows.map((d) => d.day instanceof Date),
              own: Object.hasOwn(rows[1], "__proto__"),
              empty: Array.isArray(none) && none.length === 0,
            };
            """
        ),
        variables={"rows": rows, "none": rows.clear()},
    ) as notebook:
        assert notebook.data["shape"].to_python() == {
            "array": True,
            "keys": ["id", "day", "__proto__"],
            "dates": [True, False],
            "own": True,
            "empty": True,
        }


def test_series_and_arrays_travel_as_lists() -> None:
    values = {"series": pl.Series([1, 2]), "index": pd.Series([0.5]), "grid": np.eye(2)}
    assert wire_variables(obs.Notebook(variables=values)) == {
        "series": [1, 2],
        "index": [0.5],
        "grid": [[1.0, 0.0], [0.0, 1.0]],
    }


def test_a_variable_change_sends_only_that_variable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = obs.Notebook(variables={"rows": [{"x": 1}] * 1000, "gain": 1})
    session = notebook_session(notebook)
    messages: list[dict[str, Any]] = []
    monkeypatch.setattr(session.comm, "send", lambda data, **_: messages.append(data))

    notebook.variables["gain"] = 2
    notebook.variables["added"] = "new"

    assert [message["state"] for message in messages] == [
        {"_variable:gain": 2},
        {"_variable_update": {"seq": 1, "kind": "set", "names": ["gain"]}},
        {"_variable:added": "new"},
        {
            "_variable_names": ["rows", "gain", "added"],
            "_variable_update": {"seq": 2, "kind": "set", "names": ["added"]},
        },
    ]


def test_replacing_variables_sends_only_the_ones_that_differ(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = obs.Notebook(variables={"rows": [{"x": 1}], "gain": 1})
    session = notebook_session(notebook)
    messages: list[dict[str, Any]] = []
    monkeypatch.setattr(session.comm, "send", lambda data, **_: messages.append(data))

    notebook.variables = {"rows": [{"x": 1}], "gain": 2}

    assert messages[0]["state"] == {"_variable:gain": 2}
    assert messages[1]["state"]["_variable_update"]["names"] == ["rows", "gain"]


def test_variable_snapshots_decode_values_when_they_are_read() -> None:
    notebook = obs.Notebook(variables={"rows": [{"x": 1}], "gain": 1})
    rows = notebook.variables["rows"]

    notebook.variables["gain"] = 2

    assert notebook.variables["rows"] is rows
    assert repr(notebook.state.variables) == repr({"rows": rows, "gain": 2})


def test_changes_between_equal_python_values_reach_views_and_observers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    notebook = obs.Notebook(variables={"flag": 1})
    session = notebook_session(notebook)
    messages: list[dict[str, Any]] = []
    monkeypatch.setattr(session.comm, "send", lambda data, **_: messages.append(data))
    states: list[Any] = []
    notebook.observe(lambda change: states.append(change["new"]), names="state")

    notebook.variables["flag"] = True

    assert wire_variables(notebook)["flag"] is True
    assert next(message["state"] for message in messages) == {"_variable:flag": True}
    assert [state.variables["flag"] for state in states] == [True]
    notebook.close()


def test_dates_survive_copying_the_variables() -> None:
    day = dt.date(2024, 3, 1)
    moment = dt.datetime(2024, 3, 1, 12, tzinfo=dt.UTC)
    notebook = obs.Notebook(variables={"day": day, "moment": moment})
    wire = notebook._controller.revision.variables
    assert notebook.variables == {"day": day, "moment": moment}
    notebook.variables = {**notebook.variables}
    assert notebook._controller.revision.variables == wire


def test_arrow_tables_are_rows_and_lazy_frames_ask_to_be_collected() -> None:
    notebook = obs.Notebook(variables={"rows": pa.table({"id": [1, 2]})})
    assert notebook.variables["rows"] == ({"id": 1}, {"id": 2})
    with pytest.raises(TypeError, match=r"collect\(\)"):
        notebook.variables["rows"] = pl.DataFrame({"id": [1]}).lazy()
