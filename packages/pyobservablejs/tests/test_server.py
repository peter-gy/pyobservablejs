from __future__ import annotations

import asyncio
import datetime
import gc
import gzip
import math
import os
import pathlib
import struct
import subprocess
import sys
import threading
import weakref
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Literal, cast

import observablejs as obs
import pytest
from observablejs._host import EngineHost

pytest.importorskip("observablejs._engine")


@pytest.fixture
def evaluation_engines(monkeypatch: pytest.MonkeyPatch) -> list[EngineHost]:
    from observablejs import _execution

    engines: list[EngineHost] = []
    start = _execution._start_engine

    def track(*args: Any) -> EngineHost:
        engine = start(*args)
        engines.append(engine)
        return engine

    monkeypatch.setattr(_execution, "_start_engine", track)
    return engines


def test_names_and_graph_do_not_execute_cells_or_open_widgets() -> None:
    with obs.Notebook(
        obs.js("const x = 3", key="input"),
        obs.js('throw new Error("must not execute"); const y = x * 2', key="result"),
    ) as notebook:
        assert tuple(notebook.data) == ("x", "y")
        assert notebook.cells["result"].upstream() == (notebook.cells["input"],)
        assert notebook.cells["input"].downstream() == (notebook.cells["result"],)
        assert notebook._session is None


def test_graph_traversals_preserve_direction_scope_and_cycles() -> None:
    with obs.Notebook(
        obs.ojs("a = b", key="a", id=10),
        obs.ojs("b = a", key="b", id=30),
        obs.ojs("c = a + b", key="c", id=20),
        obs.ojs("d = c", key="d", id=40),
    ) as notebook:
        assert notebook.cells["d"].upstream(transitive=False) == (notebook.cells["c"],)
        assert notebook.cells["d"].upstream() == notebook.cells[:3]
        assert notebook.cells["a"].upstream() == (notebook.cells["b"],)
        assert notebook.cells["b"].downstream() == (
            notebook.cells["a"],
            notebook.cells["c"],
            notebook.cells["d"],
        )
        assert notebook.cells["b"].downstream(transitive=False) == (
            notebook.cells["a"],
            notebook.cells["c"],
        )
        with notebook.with_variables(a=1) as bound:
            assert bound.cells["d"].upstream() == bound.cells[:3]
            assert bound.cells["a"].upstream() == (bound.cells["b"],)


def test_selected_reads_bindings_and_detached_python_values() -> None:
    with obs.Notebook(
        obs.js("const x = 3; const unused = 4", key="input"),
        obs.js("const rows = [{value: x * 2}]", key="result"),
        obs.js('throw new Error("outside selection")', key="other"),
    ) as notebook:
        reference = notebook.data["rows"]
        assert reference.cell is notebook.cells["result"]
        value = reference.to_python()
        assert value == [{"value": 6}]
        assert isinstance(value, list)
        assert isinstance(value[0], dict)
        cast(dict[str, object], value[0])["value"] = 99
        assert reference.to_python() == [{"value": 6}]
        notebook.variables.update({"x": 10})
        assert reference.to_python() == [{"value": 20}]
        del notebook.variables["x"]
        assert reference.to_python() == [{"value": 6}]
        with notebook.with_variables(x=7) as bound:
            assert bound.data["rows"].to_python() == [{"value": 14}]
        assert reference.to_python() == [{"value": 6}]


@pytest.mark.parametrize("engine", ["embedded", "chromium"])
def test_dataframes_preserve_nested_values_projection_and_binary_reads(
    engine: Literal["embedded", "chromium"],
) -> None:
    import pandas as pd
    import polars as pl
    import pyarrow as pa

    with obs.Notebook(
        obs.js(
            """
const rows = [
 {a: input, b: "one", coords: [1,2], nested: {values: [[3,4]]}},
 {a: 2, b: "two", coords: [], nested: {values: []}}
];
const bytes = new Uint8Array([0, 128, 255]);
""",
            key="data",
        ),
        variables={"input": 1},
    ) as notebook:
        data = notebook.data.using(engine=engine)
        rows = data["rows"]
        expected = [
            {"a": 1, "b": "one", "coords": [1, 2], "nested": {"values": [[3, 4]]}},
            {"a": 2, "b": "two", "coords": [], "nested": {"values": []}},
        ]
        polars_frame, pandas_frame, arrow_table = (
            rows.to_polars(),
            rows.to_pandas(),
            rows.to_arrow(),
        )
        assert isinstance(polars_frame, pl.DataFrame)
        assert isinstance(pandas_frame, pd.DataFrame)
        assert isinstance(arrow_table, pa.Table)
        assert polars_frame.to_dicts() == expected
        assert pandas_frame.to_dict("records") == expected
        assert arrow_table.to_pylist() == expected
        assert rows.select("a")[1:2].to_polars().to_dicts() == [{"a": 2}]
        assert rows.select("a")[:1].to_python() == [{"a": 1}]
        description = rows.describe()
        assert description.row_count == 2
        assert description.schema_source == "sampled"
        assert data["bytes"].to_python() == b"\x00\x80\xff"
        notebook.variables.update({"input": 7})
        assert rows.select("a", "b").to_python() == [
            {"a": 7, "b": "one"},
            {"a": 2, "b": "two"},
        ]


def test_discovery_keeps_data_when_other_cells_fail_and_pins_revisions() -> None:
    with obs.Notebook(
        obs.js("const rows = [{a: x}]"),
        obs.js('throw new Error("bad chart")'),
        variables={"x": 1},
    ) as notebook:
        catalog = notebook.data.discover()
        assert catalog.errors[0].message == "bad chart"
        assert catalog.datasets.keys() == ("rows",)
        reference = catalog.datasets["rows"]
        assert reference.describe().schema == {"a": "number"}
        assert reference.to_python() == [{"a": 1}]
        notebook.variables.update({"x": 2})
        with pytest.raises(obs.errors.ObservableError, match="stale"):
            reference.to_python()
        assert notebook.data["rows"].to_python() == [{"a": 2}]


def test_static_attachment_lineage_and_file_loading() -> None:
    with obs.Notebook(
        obs.js('const raw = await FileAttachment("data.json").json()', key="load"),
        obs.js("const result = raw.items", key="result"),
        files={"data.json": "data:application/json,%7B%22items%22:[1,2]%7D"},
    ) as notebook:
        ref = notebook.data["result"]
        assert ref.sources == (
            obs.types.DataSource("file", "data.json", notebook.files["data.json"].url),
        )
        assert notebook.cells["load"].files == ("data.json",)
        assert ref.to_python() == [1, 2]
        assert notebook.files["data.json"].to_python() == {"items": [1, 2]}


def test_supplied_imports_preserve_keys_and_python_binding_lifecycle() -> None:
    with (
        obs.Notebook(obs.ojs("x = 7")) as dependency,
        obs.Notebook.from_observablehq_document(
            {
                "id": "0123456789abcdef",
                "nodes": [
                    {
                        "id": 1,
                        "mode": "js",
                        "value": 'import {x} from "@test/dependency"',
                    },
                    {"id": 2, "mode": "js", "value": "answer = x * 6"},
                ],
                "resolutions": [
                    {
                        "type": "notebook",
                        "specifier": "@test/dependency",
                        "value": "fedcba9876543210@4",
                    }
                ],
            },
            imports={"@test/dependency": dependency},
        ) as notebook,
    ):
        assert tuple(notebook.data) == ("x", "answer")
        answer = notebook.cells["cell-2"]
        assert notebook.data["answer"].cell is answer
        assert answer.upstream() == (notebook.cells["cell-1"],)
        reference = notebook.data.using(network=False)["answer"]
        assert reference.to_python() == 42
        assert notebook.variables == {}
        notebook.variables.update({"x": 3})
        assert reference.to_python() == 18
        assert notebook.variables == {"x": 3}
        del notebook.variables["x"]
        assert reference.to_python() == 42
        assert notebook.variables == {}


def test_python_types_and_console_output() -> None:
    date = datetime.datetime(2026, 1, 2, tzinfo=datetime.UTC)
    with obs.Notebook(
        obs.js(
            'console.log("keep stdout framed"); const result = {number, date, infinity, bytes: Array.from(bytes)}'
        ),
        variables={
            "number": 2**64,
            "date": date,
            "infinity": math.inf,
            "bytes": b"abc",
        },
    ) as notebook:
        assert notebook.data["result"].to_python() == {
            "number": 2**64,
            "date": date,
            "infinity": math.inf,
            "bytes": [97, 98, 99],
        }


def test_cell_reads_and_diagnostic_recovery() -> None:
    with obs.Notebook(
        obs.js(
            'if (x === 0) throw new Error("zero", {cause: new Error("inner")}); const result = 10 / x',
            key="calc",
        ),
        variables={"x": 0},
    ) as notebook:
        reference = notebook.cells["calc"].data
        with pytest.raises(obs.errors.NotebookError) as caught:
            reference.to_python()
        diagnostic = caught.value.diagnostics[0]
        assert diagnostic.cell and diagnostic.cell.key == "calc"
        assert diagnostic.cause and diagnostic.cause.message == "inner"
        notebook.variables.update({"x": 2})
        assert reference.to_python() == 5


def test_reads_share_one_evaluation_for_each_engine_configuration() -> None:
    async def run() -> None:
        with obs.Notebook(
            obs.js("const identity = crypto.randomUUID()", key="cell")
        ) as notebook:
            root, scoped = await asyncio.gather(
                notebook.data.aio["identity"].to_python(),
                notebook.data.aio[notebook.cells["cell"]].to_python(),
            )
            assert scoped == root
            assert notebook.cells["cell"].data.to_python() == root
            assert notebook.data["identity"].to_python() == root
            offline = notebook.data.using(network=False)["identity"].to_python()
            assert offline != root
            assert notebook.data.using(network=False)["identity"].to_python() == offline

    asyncio.run(run())


def test_discovery_reuses_enclosing_reads_and_isolates_exact_catalog_scopes() -> None:
    with obs.Notebook(
        obs.js("const rows = [{id: crypto.randomUUID()}]", key="rows"),
        obs.js("const other = [{value: 2}]", key="other"),
        obs.js('throw new Error("unrelated chart")', key="unrelated"),
    ) as notebook:
        catalog = notebook.data.discover("rows", "other")
        assert not catalog.errors
        rows = catalog.datasets["rows"].to_python()
        assert notebook.data["rows"].to_python() == rows
        assert notebook.cells["rows"].data.to_python() == rows
        assert (
            asyncio.run(notebook.data.aio[notebook.cells["rows"]].to_python()) == rows
        )
        repeated = notebook.data.discover("other", "rows")
        assert repeated.datasets["rows"].to_python() == rows
        scoped = notebook.data.discover("rows")
        assert scoped.datasets.keys() == ("rows",)
        assert scoped.datasets["rows"].to_python() != rows
        full = notebook.data.discover()
        assert full.errors[0].message == "unrelated chart"
        assert full.datasets.keys() == ("rows", "other")
        assert (
            notebook.data.discover(*notebook.cells).datasets["rows"].to_python()
            == full.datasets["rows"].to_python()
        )


def test_python_owned_inputs_bypass_browser_controls() -> None:
    with obs.Notebook(
        obs.ojs('viewof input = { throw new Error("browser control") }'),
        obs.ojs("answer = input * 2"),
        variables={"input": 3},
    ) as notebook:
        assert notebook.data["answer"].to_python() == 6
        del notebook.variables["input"]
        with pytest.raises(obs.errors.NotebookError, match="browser control"):
            notebook.data["answer"].to_python()


def test_async_headless_reads_and_discovery() -> None:
    async def run() -> None:
        with obs.Notebook(
            obs.js("const rows = [{value: 7}]"), obs.js('throw new Error("bad chart")')
        ) as notebook:
            data = notebook.data.aio
            assert await data["rows"].to_python() == [{"value": 7}]
            assert (await data["rows"].to_polars()).height == 1
            catalog = await data.discover()
            assert catalog.errors
            assert await catalog.datasets["rows"].to_python() == [{"value": 7}]

    asyncio.run(run())


def test_timeout_ends_noncooperative_execution() -> None:
    with (
        obs.Notebook(obs.js("while (true) {} const result = 1")) as notebook,
        pytest.raises(obs.errors.NotebookTimeoutError),
    ):
        notebook.data["result"].to_python(timeout=0.2)


def test_notebook_code_has_no_host_runtime_access() -> None:
    with obs.Notebook(
        obs.js(
            "const globals = ['Deno', 'process', '__pyobservablejsHost']"
            ".map((name) => typeof globalThis[name])"
        )
    ) as notebook:
        assert notebook.data["globals"].to_python() == [
            "undefined",
            "undefined",
            "undefined",
        ]


@pytest.mark.parametrize("engine", ["embedded", "chromium"])
def test_remote_attachments_and_modules_work_by_default(
    engine: Literal["embedded", "chromium"],
) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            module = self.path == "/module.js"
            payload = (
                b"export const factor = 2;"
                if module
                else gzip.compress(
                    b'[{"State":"CA","Value":7},{"State":"NY","Value":3}]'
                )
            )
            self.send_response(200)
            self.send_header(
                "Content-Type", "text/javascript" if module else "application/json"
            )
            if not module:
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    host = f"127.0.0.1:{server.server_port}"
    try:
        with obs.Notebook(
            obs.js(f"""
const data = await FileAttachment("source.json").json();
const {{factor}} = await import("http://{host}/module.js");
data.forEach((row, i) => data[i] = ({{state: row.State, total: +row.Value * factor}}));
"""),
            files={"source.json": f"http://{host}/source.json"},
        ) as notebook:
            data = (
                notebook.data
                if engine == "embedded"
                else notebook.data.using(engine=engine)
            )
            expected = [{"state": "CA", "total": 14}, {"state": "NY", "total": 6}]
            assert data["data"].to_polars().to_dicts() == expected
            assert notebook.files["source.json"].to_python() == [
                {"State": "CA", "Value": 7},
                {"State": "NY", "Value": 3},
            ]
            assert (
                notebook.data.using(engine=engine, network=[host])["data"].to_python()
                == expected
            )
            with pytest.raises(obs.errors.NotebookError):
                notebook.data.using(engine=engine, network=False)["data"].to_python(
                    timeout=5
                )
    finally:
        server.shutdown()
        server.server_close()
        worker.join()


@pytest.mark.parametrize(
    ("cache_control", "requests"), [("max-age=600", 1), ("no-store", 2)]
)
def test_processes_reuse_remote_modules_within_their_cache_lifetime(
    tmp_path: pathlib.Path, cache_control: str, requests: int
) -> None:
    served: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            served.append(self.path)
            payload = b"export const answer = 42;"
            self.send_response(200)
            self.send_header("Content-Type", "text/javascript")
            self.send_header("Cache-Control", cache_control)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    script = f"""
import observablejs as obs
source = 'const {{answer}} = await import("http://127.0.0.1:{server.server_port}/answer.js")'
with obs.Notebook(obs.js(source)) as notebook:
    assert notebook.data["answer"].to_python() == 42
"""
    environment = {**os.environ, "PYOBSERVABLEJS_CACHE_DIR": str(tmp_path)}
    try:
        for _ in range(2):
            subprocess.run(
                [sys.executable, "-c", script], env=environment, check=True, timeout=60
            )
    finally:
        server.shutdown()
        server.server_close()
        worker.join()
    assert served == ["/answer.js"] * requests


def test_chromium_canvas_reads_and_png_pixel_density() -> None:
    with obs.Notebook(
        obs.js(
            """
            if (devicePixelRatio !== expectedScale) {
                throw new Error("Pixel density must be set before evaluation");
            }
            const canvas = document.createElement("canvas");
            canvas.width = 24 * devicePixelRatio;
            canvas.height = 16 * devicePixelRatio;
            canvas.style.width = "24px";
            canvas.style.height = "16px";
            const ctx = canvas.getContext("2d");
            ctx.fillStyle = "red";
            ctx.fillRect(0, 0, canvas.width, canvas.height);
            display(canvas);
            const pixels = Array.from(ctx.getImageData(0, 0, 1, 1).data);
            """,
            key="chart",
        ),
        variables={"expectedScale": 1},
    ) as notebook:
        assert notebook.data.using(engine="chromium")["pixels"].to_python() == [
            255,
            0,
            0,
            255,
        ]
        png = notebook.render_png("chart")
        assert png.startswith(b"\x89PNG")
        width, height = struct.unpack(">II", png[16:24])
        for scale in (0.5, 2):
            notebook.variables.update({"expectedScale": scale})
            scaled = notebook.render_png("chart", scale=scale)
            assert struct.unpack(">II", scaled[16:24]) == (
                width * scale,
                height * scale,
            )


def test_png_holds_the_notebook_without_the_page_around_it() -> None:
    def size(cell: str, **options: Any) -> tuple[int, int]:
        with obs.Notebook(obs.js(cell), **options) as notebook:
            return struct.unpack(">II", notebook.render_png()[16:24])

    line = "display(document.createTextNode('one line'));"
    tall = (
        "const box = document.createElement('div');"
        "box.style.height = '900px'; display(box);"
    )
    width, height = size(line)
    assert size(line, theme="midnight") == (width, height)
    assert height < 120
    assert size(tall)[1] > 900


def test_collecting_a_notebook_closes_its_engines(
    evaluation_engines: list[EngineHost],
) -> None:
    notebook = obs.Notebook(obs.js("const x=1"))
    assert notebook.data["x"].to_python() == 1
    reference = weakref.ref(notebook)
    del notebook
    gc.collect()
    assert reference() is None
    assert evaluation_engines
    assert all(engine.closed for engine in evaluation_engines)


def test_chromium_layout_notifications_do_not_fail_data_reads() -> None:
    with obs.Notebook(
        obs.js("""
const box = document.createElement("div");
box.style.width = "100px";
display(box);
let notifications = 0;
await new Promise(resolve => {
 const observer = new ResizeObserver(() => {
  if (++notifications === 2) { observer.disconnect(); resolve(); }
  else box.style.width = "101px";
 });
 observer.observe(box);
 invalidation.then(() => observer.disconnect());
});
const answer = 42;
""")
    ) as notebook:
        assert notebook.data.using(engine="chromium")["answer"].to_python() == 42


def test_discovery_retains_values_after_background_notebook_errors() -> None:
    with obs.Notebook(
        obs.js("""
const reported = new Promise(resolve => globalThis.addEventListener("unhandledrejection", () => resolve(), {once:true}));
Promise.reject(new Error("background chart failed"));
await reported;
const rows = [{value: 7}];
""")
    ) as notebook:
        catalog = notebook.data.discover(timeout=5)
        assert catalog.errors[0].origin == "notebook"
        assert catalog.errors[0].message == "background chart failed"
        assert catalog.datasets["rows"].to_python() == [{"value": 7}]


def test_empty_arrow_field_names_survive_polars_conversion() -> None:
    with obs.Notebook(obs.js('const rows = [{"":1, nested:{"":2}}]')) as notebook:
        assert notebook.data["rows"].to_polars().to_dicts() == [
            {"": 1, "nested": {"": 2}}
        ]


def test_missing_nested_list_and_struct_values_become_null() -> None:
    with obs.Notebook(
        obs.js("const rows = [{a:{list:[1,2], object:{value:3}}},{a:{}},{}]")
    ) as notebook:
        assert notebook.data["rows"].to_polars().to_dicts() == [
            {"a": {"list": [1, 2], "object": {"value": 3}}},
            {"a": {"list": None, "object": None}},
            {"a": None},
        ]


def test_cells_that_define_the_same_name_are_read_by_cell() -> None:
    async def check(notebook: obs.Notebook) -> None:
        selected = notebook.cells["selected"]
        reference = notebook.data.aio[selected]
        assert await reference.to_python() == [{"x": 1}, {"x": 2}]
        assert reference.cell is selected
        assert (await reference.describe()).row_count == 2
        catalog = await notebook.data.aio.discover(selected)
        assert not catalog.errors
        assert catalog.datasets.keys() == ("rows",)
        assert await catalog.datasets["rows"].to_python() == [{"x": 1}, {"x": 2}]

    with obs.Notebook(
        obs.js("const rows = [{x: 1}, {x: 2}]", key="selected"),
        obs.js("const rows = [{x: 9}]", key="same-name"),
        obs.js('throw new Error("outside selected scope")', key="other"),
    ) as notebook:
        selected = notebook.cells["selected"]
        assert selected.data.describe().row_count == 2
        assert not notebook.data.discover(selected).errors
        with pytest.raises(KeyError, match="Several cells define 'rows'"):
            notebook.data["rows"]
        asyncio.run(check(notebook))


def test_pandas_preserves_nullable_integers_and_distinguishes_nan_from_null() -> None:
    with obs.Notebook(
        obs.js(
            "const rows = [{id:9007199254740993n, value:null, nested:[{x:1}]}, {id:null, value:NaN, nested:null}]"
        )
    ) as notebook:
        rows = notebook.data["rows"]
        frame = rows.to_pandas()
        values = frame.to_dict("records")
        assert values[0] == {
            "id": 9007199254740993,
            "value": None,
            "nested": [{"x": 1}],
        }
        assert values[1]["id"] is None
        assert math.isnan(values[1]["value"])
        assert values[1]["nested"] is None


def test_async_discovered_references_expire_before_read_and_describe() -> None:
    async def run() -> None:
        with obs.Notebook(
            obs.js("const rows = [{value: x}]"), variables={"x": 1}
        ) as notebook:
            catalog = await notebook.data.aio.discover()
            rows = catalog.datasets["rows"]
            notebook.variables = {"x": 2}
            with pytest.raises(obs.errors.StaleViewError, match="expired"):
                await rows.to_python()
            with pytest.raises(obs.errors.StaleViewError, match="expired"):
                await rows.describe()
            assert await notebook.data.aio["rows"].to_python() == [{"value": 2}]

    asyncio.run(run())


def test_cancelled_noncooperative_read_stops_execution_and_can_recover(
    evaluation_engines: list[EngineHost],
) -> None:
    entered = threading.Event()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(204)
            self.end_headers()
            entered.set()

        def log_message(self, format: str, *args: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()

    async def run() -> None:
        url = f"http://127.0.0.1:{server.server_port}/"
        source = f'const result = spin ? await fetch("{url}").then(() => {{ while (true) {{}} }}) : 1'
        with obs.Notebook(obs.js(source), variables={"spin": False}) as notebook:
            data = notebook.data.aio
            assert await data["result"].to_python() == 1
            notebook.variables.update({"spin": True})
            task = asyncio.create_task(data["result"].to_python())
            assert await asyncio.to_thread(entered.wait, 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert evaluation_engines
            assert all(engine.closed for engine in evaluation_engines)
            notebook.variables.update({"spin": False})
            assert await data["result"].to_python() == 1

    try:
        asyncio.run(run())
    finally:
        server.shutdown()
        worker.join()
        server.server_close()


@pytest.mark.parametrize(
    "prepared_analysis", [False, True], ids=["inspection", "evaluation"]
)
def test_cancelled_cold_acquisition_closes_engine_before_returning(
    monkeypatch: pytest.MonkeyPatch,
    evaluation_engines: list[EngineHost],
    prepared_analysis: bool,
) -> None:
    entered = threading.Event()
    released = threading.Event()
    created: list[EngineHost] = []
    original_wait = EngineHost._wait_ready
    original_close = EngineHost.close

    def pause_startup(engine: EngineHost) -> None:
        if not created and engine in evaluation_engines:
            created.append(engine)
            entered.set()
            assert released.wait(5)
        original_wait(engine)

    def close(engine: EngineHost) -> None:
        original_close(engine)
        released.set()

    async def run(notebook: obs.Notebook) -> None:
        task = asyncio.create_task(notebook.data.aio["result"].to_python())
        assert await asyncio.to_thread(entered.wait, 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert created[0].closed
        assert await notebook.data.aio["result"].to_python() == 42

    with obs.Notebook(obs.js("const result = 42")) as notebook:
        if prepared_analysis:
            assert tuple(notebook.data) == ("result",)
        monkeypatch.setattr(EngineHost, "_wait_ready", pause_startup)
        monkeypatch.setattr(EngineHost, "close", close)
        asyncio.run(run(notebook))


@pytest.mark.parametrize("engine", ["embedded", "chromium"])
def test_html_rendering_returns_what_the_selected_cells_display(
    engine: Literal["embedded", "chromium"],
) -> None:
    with obs.Notebook(
        obs.js("const total = 40 + amount;", key="total"),
        obs.js(
            """
            const label = document.createElement("b");
            label.append(total);
            display(label);
            """,
            key="summary",
        ),
        obs.js(
            """
            const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            svg.setAttribute("width", total);
            display(svg);
            """,
            key="chart",
        ),
        obs.js('throw new Error("outside selection")', key="broken"),
        variables={"amount": 2},
    ) as notebook:
        chart = notebook.cells["chart"]
        page = notebook.render_html(chart, "summary", engine=engine)
        assert page.index("<b>42</b>") < page.index('<svg width="42">')
        assert notebook.render_html("total", engine=engine) == ""
        with pytest.raises(obs.errors.NotebookError, match="outside selection"):
            notebook.render_html(engine=engine)
        with pytest.raises(obs.errors.SerializationError, match="rendered element"):
            chart.data.to_python()


def test_references_compose_paths_columns_and_rows() -> None:
    with obs.Notebook(
        obs.js(
            """
            const report = {
                rows: Array.from({length: 10}, (_, id) => ({id, half: id / 2, "a b": -id})),
                labels: {en: ["one", "two"]}
            };
            """,
            key="report",
        ),
        obs.js("1 + report.rows.length", key="count"),
    ) as notebook:
        report = notebook.data["report"]
        rows = report["rows"]
        assert report["labels"]["en"][1].to_python() == "two"
        assert rows[2]["id"].to_python() == 2
        assert rows[2:8][1:3].select("id").to_python() == [{"id": 3}, {"id": 4}]
        assert rows[8:].to_polars()["a b"].to_list() == [-8, -9]
        assert rows[3:3].to_python() == []
        assert rows.select("half", "id").to_arrow().column_names == ["half", "id"]
        assert rows.describe().schema == {
            "id": "number",
            "half": "number",
            "a b": "number",
        }
        assert notebook.cells["count"].data.to_python() == 11
        assert notebook.cells["count"].data.describe().kind == "number"
        assert (report.name, rows.cell) == ("report", notebook.cells["report"])


def test_references_reject_selections_they_cannot_express() -> None:
    with obs.Notebook(
        obs.js("const rows = [1, 2]", key="cell"),
        obs.js("rows.length", key="count"),
        variables={"rate": 2},
    ) as notebook:
        rows = notebook.data["rows"]
        with pytest.raises(TypeError, match="until it is read"):
            iter(cast(Any, rows))
        with pytest.raises(TypeError, match="before selecting columns or rows"):
            rows[:1][0]
        for selection in (slice(None, None, 2), slice(-1, None), slice("a", None)):
            with pytest.raises(ValueError, match="non-negative bounds"):
                rows[selection]
        with pytest.raises(ValueError, match="non-negative"):
            rows[-1]
        with pytest.raises(TypeError, match="by name or index"):
            rows[cast(Any, 1.5)]
        with pytest.raises(TypeError, match="column names"):
            rows.select()
        for name, message in (
            ("rwos", "Did you mean 'rows'"),
            ("count", r"notebook\.cells\['count'\]\.data"),
            ("rate", r"notebook\.variables\['rate'\]"),
        ):
            with pytest.raises(KeyError, match=message):
                notebook.data[name]
        with (
            obs.Notebook(obs.js("1", key="other")) as other,
            pytest.raises(ValueError, match="another notebook"),
        ):
            notebook.data[other.cells["other"]]
        assert ("rows" in notebook.data, "rate" in notebook.data) == (True, False)


def test_missing_imports_name_both_remedies_offline() -> None:
    with obs.Notebook(
        obs.js('import {rate} from "observable:@me/rates";\nconst twice = rate * 2;')
    ) as notebook:
        assert notebook.cells[0].imports == (
            obs.types.ImportInfo(
                "static",
                "observable:@me/rates",
                "https://observablehq.com/@me/rates",
                (obs.types.ImportBinding("rate", "rate"),),
                (),
            ),
        )
        with pytest.raises(obs.errors.NotebookError, match="imports=.*network="):
            notebook.data.using(network=["example.test"])["twice"].to_python()


def test_supplied_imports_keep_their_own_attachments_and_imports() -> None:
    with (
        obs.Notebook(obs.js("const base = 10;")) as base,
        obs.Notebook(
            obs.js(
                'import {base} from "observable:@me/base";\n'
                'const rows = await FileAttachment("rows.json").json();\n'
                "const total = base + rows.length;"
            ),
            files={"rows.json": "data:application/json,[1,2]"},
            imports={"@me/base": base},
        ) as middle,
        obs.Notebook(
            obs.js('import {total} from "observable:@me/middle";', key="import"),
            obs.md("Total ${total}", key="text"),
            imports={"@me/middle": middle},
        ) as notebook,
    ):
        assert notebook.data["total"].to_python() == 12
        offline = notebook.render_html("text", network=False)
        assert "Total 12" in offline
        with notebook.with_variables(unused=1) as bound:
            assert bound.data["total"].to_python() == 12


def test_duckdb_in_the_embedded_engine_names_the_engines_that_run_it() -> None:
    with (
        obs.Notebook(obs.sql("SELECT 1 AS x", key="rows", output="rows")) as notebook,
        pytest.raises(obs.errors.NotebookError, match="headless Chromium"),
    ):
        notebook.data["rows"].to_python()


def test_grouped_maps_are_read_as_dictionaries() -> None:
    with obs.Notebook(
        obs.js(
            """
            const totals = d3.rollup(rows, (v) => d3.sum(v, (d) => d.n), (d) => d.region, (d) => d.year);
            const byObject = new Map([[{id: 1}, "a"]]);
            const mixed = new Map([[1, "one"], [true, "yes"]]);
            """,
            key="groups",
        ),
        variables={
            "rows": [
                {"region": "north", "year": 2025, "n": 1},
                {"region": "north", "year": 2026, "n": 2},
                {"region": "south", "year": 2026, "n": 3},
            ]
        },
    ) as notebook:
        totals = notebook.data["totals"]
        assert totals.to_python() == {"north": {2025: 1, 2026: 2}, "south": {2026: 3}}
        assert totals["north"][2026].to_python() == 2
        assert notebook.data["byObject"].to_python() == [({"id": 1}, "a")]
        assert notebook.data["mixed"].to_python() == [(1, "one"), (True, "yes")]


def test_dataframe_round_trips_keep_text_integers_and_empty_columns() -> None:
    import polars as pl

    frame = pl.DataFrame(
        {"region": ["N", "S"], "year": [2025, 2026], "rate": [1.0, 0.5]}
    )
    with obs.Notebook(
        obs.js(
            "const copy = rows.map((d) => ({...d})); const none = rows.filter(() => false);"
        ),
        variables={"rows": frame},
    ) as notebook:
        copy = notebook.data["copy"]
        assert copy.to_polars().equals(frame)
        assert copy[:1].to_polars().schema == frame.schema
        assert frame.join(copy.to_polars(), on=["region", "year"]).height == 2
        none = notebook.data["none"]
        assert none.to_polars().shape == (0, 0)
        assert none.select("region", "year").to_polars().columns == ["region", "year"]
        assert none.describe().columns == ()


def test_references_select_rows_of_tables_and_plain_arrays() -> None:
    with obs.Notebook(
        obs.js(
            """
            const table = aq.table({id: [1, 2, 3], name: ["a", "b", "c"]});
            const pairs = [[1, 2], [3, 4], [5, 6]];
            const sparse = [{a: 1}, null];
            """
        )
    ) as notebook:
        assert notebook.data["table"][1].to_python() == {"id": 2, "name": "b"}
        assert notebook.data["pairs"][1:].to_python() == [[3, 4], [5, 6]]
        assert notebook.data["sparse"][:1].to_python() == [{"a": 1}]


@pytest.mark.parametrize(
    ("select", "message"),
    [
        (lambda data: data["rows"]["id"], "Select it as a column"),
        (lambda data: data["rows"][5], "Index 5 is outside the 2 items"),
        (lambda data: data["rows"].select("idd"), "Unknown dataset column: idd"),
        (lambda data: data["config"]["themes"], 'No property "themes".*theme, n'),
        (lambda data: data["config"]["n"]["x"], 'Cannot read "x" from a number'),
    ],
)
def test_failed_selections_say_what_the_value_has(select: Any, message: str) -> None:
    with obs.Notebook(
        obs.js('const rows = [{id: 1}, {id: 2}]; const config = {theme: "air", n: 1};')
    ) as notebook:
        with pytest.raises(obs.errors.ReadError, match=message) as caught:
            select(notebook.data).to_python()
        assert "\n" not in str(caught.value)
        assert caught.value.diagnostics[0].stack


def test_values_without_a_python_equivalent_are_named() -> None:
    with obs.Notebook(
        obs.js(
            "const bins = d3.bin()([1, 2, 3]); const run = () => 1; const table = {run};"
        )
    ) as notebook:
        for name, part in (
            ("bins", r"an array with extra properties \(x0, x1\)"),
            ("run", "a function"),
            ("table", "a function"),
        ):
            with pytest.raises(obs.errors.SerializationError, match=part):
                notebook.data[name].to_python()
        with pytest.raises(obs.errors.ReadError, match="function is not a dataset"):
            notebook.data["run"].to_polars()


def test_errors_name_the_cell_and_input_that_failed() -> None:
    with obs.Notebook(
        obs.js("const source = missing + 1;", key="source"),
        obs.js("const total = source * 2;", key="total"),
        obs.js("const broken = ;", key="broken"),
        obs.js('const rows = FileAttachment("rows.csv").csv();', key="rows"),
    ) as notebook:
        with pytest.raises(obs.errors.NotebookError, match="source failed: missing is"):
            notebook.data["total"].to_python()
        with pytest.raises(KeyError, match="NotebookCell\\('broken'.*Unexpected token"):
            notebook.data["broken"]
        with pytest.raises(
            obs.errors.NotebookError, match='No file is registered as "rows'
        ):
            notebook.data["rows"].to_python()


def test_references_compare_by_selection_and_have_no_truth_value() -> None:
    with obs.Notebook(obs.js("const n = 1; const m = 1;", key="cell")) as notebook:
        n = notebook.data["n"]
        assert n == notebook.data["n"]
        assert n != notebook.data["m"]
        assert notebook.cells["cell"].data == notebook.data[notebook.cells["cell"]]
        assert len({n, notebook.data["n"], n["x"]}) == 2
        with pytest.raises(TypeError, match=r"compare.*to_python\(\)"):
            assert n == 1
        with pytest.raises(TypeError, match=r"test.*to_python\(\)"):
            assert n
        catalog = notebook.data.discover()
        assert "n" not in catalog.datasets


def test_concurrent_writes_and_reads_end_on_the_latest_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from observablejs._controller import NotebookController

    with obs.Notebook(
        obs.js("const total = `${a}:${b}`;"), variables={"a": 0, "b": 0}
    ) as notebook:
        total = notebook.data["total"]
        assert total.to_python() == "0:0"
        original = NotebookController.set_trait
        during: list[object] = []

        def read_between_traits(self: Any, name: str, value: object) -> None:
            if name in {"_variables", "_variable_update"}:
                during.append(total.to_python())
            original(self, name, value)

        monkeypatch.setattr(NotebookController, "set_trait", read_between_traits)
        notebook.variables["a"] = 5
        monkeypatch.undo()
        assert set(during) == {"5:0"}
        notebook.variables["b"] = 1
        assert total.to_python() == "5:1"


def test_cancelling_one_analysis_leaves_other_notebooks_alone() -> None:
    async def run() -> None:
        with (
            obs.Notebook(obs.js("const a = 1;")) as first,
            obs.Notebook(obs.js("const b = 2;")) as second,
        ):
            for _ in range(5):
                first._analysis_cache = second._analysis_cache = None
                cancelled = asyncio.create_task(first._analyze_async())
                kept = asyncio.create_task(second.data.aio["b"].to_python())
                await asyncio.sleep(0)
                cancelled.cancel()
                assert await kept == 2
                with pytest.raises(asyncio.CancelledError):
                    await cancelled

    asyncio.run(run())


def test_rendering_validates_the_network_policy() -> None:
    with obs.Notebook(obs.js("display(1)")) as notebook:
        for network in ("localhost", [1]):
            with pytest.raises(TypeError, match="sequence of host names"):
                notebook.render_html(network=cast(Any, network))


@pytest.mark.parametrize(
    "network", [True, ["API.observablehq.com"], ["api.observablehq.com:443"]]
)
def test_import_fetches_follow_the_network_policy(
    network: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    fetched: list[str] = []

    def fetch(specifier: str, **_options: Any) -> dict[str, Any]:
        fetched.append(specifier)
        return {"nodes": [{"id": 1, "mode": "js", "value": "rate = 3"}]}

    monkeypatch.setattr("observablejs._imports.fetch_observablehq_document", fetch)
    with obs.Notebook(
        obs.ojs('import {rate} from "@me/rates"'), obs.ojs("twice = rate * 2")
    ) as notebook:
        assert notebook.data.using(network=network)["twice"].to_python() == 6
    assert fetched == ["@me/rates"]


def test_supplied_imports_answer_pinned_specifiers_of_other_notebooks() -> None:
    pinned: obs.types.ObservableDocument = {
        "id": "0123456789abcdef",
        "nodes": [
            {"id": 1, "mode": "js", "value": 'import {leaf} from "@u/leaf"'},
            {"id": 2, "mode": "js", "value": "double = leaf * 2"},
        ],
        "resolutions": [
            {"type": "notebook", "specifier": "@u/leaf", "value": "fedcba9876543210@7"}
        ],
    }
    with (
        obs.Notebook(obs.ojs("leaf = 21")) as leaf,
        obs.Notebook.from_observablehq_document(
            pinned, imports={"@u/leaf": leaf}
        ) as middle,
        obs.Notebook(
            obs.ojs('import {double} from "@u/middle"'),
            obs.ojs("answer = double"),
            imports={"@u/middle": middle},
        ) as notebook,
    ):
        data = notebook.data.using(network=False)
        assert data["answer"].to_python() == 42


def test_conflicting_nested_imports_need_a_choice() -> None:
    def importer(value: int) -> obs.Notebook:
        leaf = obs.Notebook(obs.ojs(f"leaf = {value}"))
        return obs.Notebook(
            obs.ojs('import {leaf} from "@u/leaf"'),
            obs.ojs(f"value{value} = leaf"),
            imports={"@u/leaf": leaf},
        )

    first, second = importer(1), importer(2)
    supplied = {"@u/first": first, "@u/second": second}
    with pytest.raises(ValueError, match="different notebooks as '@u/leaf'"):
        obs.Notebook(imports=supplied)
    chosen = obs.Notebook(obs.ojs("leaf = 3"))
    with obs.Notebook(
        obs.ojs('import {value1} from "@u/first"'),
        obs.ojs('import {value2} from "@u/second"'),
        obs.ojs("both = [value1, value2]"),
        imports={**supplied, "@u/leaf": chosen},
    ) as notebook:
        assert notebook.data["both"].to_python() == [3, 3]
