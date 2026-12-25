"""Notebooks from Notebook Kit HTML and the local files beside it."""

from __future__ import annotations

import pathlib
import sqlite3
from typing import Any

import observablejs as obs
import pytest
from helpers import decode_data_url


def _write(directory: pathlib.Path, **files: str) -> None:
    for name, text in files.items():
        path = directory / name.replace("__", "/").replace("_js", ".js")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def test_from_file_attaches_the_files_and_modules_that_cells_use(
    tmp_path: pathlib.Path,
) -> None:
    _write(
        tmp_path,
        lib__scale='import {factor} from "./factor.js"; export const scale = (x) => x * factor;',
        lib__factor_js="export const factor = 10;",
        unused_js="export const unused = 1;",
    )
    (tmp_path / "rows.csv").write_text("n\n4\n", encoding="utf-8")
    with sqlite3.connect(tmp_path / "sales.db") as connection:
        connection.execute("CREATE TABLE sales (amount INTEGER)")
    source = """<!doctype html>
<notebook theme="coffee">
  <title>Local files</title>
  <script id="1" type="module">
    import {scale} from "./lib/scale";
    // import "./unused.js";
    const rows = await FileAttachment("./rows.csv").csv({typed: true});
    const total = scale(rows[0].n);
  </script>
  <script id="2" type="application/sql" database="file:sales.db" hidden>SELECT * FROM sales</script>
  <script id="4" type="application/vnd.observable.javascript">
    double = (await import("./lib/factor.js")).factor * 2
  </script>
  <script id="3" type="module">const absent = () => FileAttachment("absent.csv");</script>
</notebook>
"""
    path = tmp_path / "report.html"
    path.write_text(source, encoding="utf-8")

    with obs.Notebook.from_file(path) as notebook:
        assert (notebook.title, notebook.theme) == ("Local files", "coffee")
        assert set(notebook.files) == {
            "lib/scale",
            "lib/factor.js",
            "rows.csv",
            "sales.db",
        }
        assert notebook.files["sales.db"].mime_type == "application/vnd.sqlite3"
        assert notebook.cells[3].files == ("absent.csv",)
        assert notebook.data["total"].to_python() == 40
        assert notebook.data["double"].to_python() == 20
        assert notebook.to_html() == source


def test_python_files_take_precedence_and_provide_modules() -> None:
    module = "data:text/javascript,export const rate = 0.5;"
    with obs.Notebook(
        obs.js('import {rate} from "./config/rate.js"; const half = 8 * rate;'),
        files={"config/rate.js": module},
    ) as notebook:
        assert notebook.data["half"].to_python() == 4
        assert notebook.cells[0].imports[0].source == "./config/rate.js"


def test_from_html_attaches_local_files_only_with_a_base_path(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "rows.csv").write_text("n\n4\n", encoding="utf-8")
    source = '<notebook><script>FileAttachment("rows.csv")</script></notebook>'
    with (
        obs.Notebook.from_html(source) as bare,
        obs.Notebook.from_html(source, base_path=tmp_path) as local,
        obs.Notebook.from_html(
            source, base_path=tmp_path, files={"./rows.csv": "https://a.test/r.csv"}
        ) as remote,
    ):
        assert dict(bare.files) == {}
        assert decode_data_url(local.state.files["rows.csv"]["url"])[1] == b"n\n4\n"
        assert remote.files["rows.csv"].url == "https://a.test/r.csv"


def test_files_identify_attachments_by_normalized_path() -> None:
    record: obs.types.FileSpec = {"url": "https://a.test/chinook", "size": 3}
    with obs.Notebook(files={"./data/../chinook.db": record}) as notebook:
        assert list(notebook.files) == ["chinook.db"]
        assert "./chinook.db" in notebook.files
        assert notebook.files["data/../chinook.db"].mime_type == (
            "application/vnd.sqlite3"
        )
    with pytest.raises(ValueError, match="more than once"):
        obs.Notebook(files={"a.csv": "https://a.test/1", "./a.csv": "https://a.test/2"})


def test_html_cells_carry_their_metadata() -> None:
    source = (
        '<notebook><script id="17" type="application/sql" '
        'data-pyobservablejs-key="query" database="var:db" output="rows" '
        'since="2026-01-02" pinned hidden>select 1</script>'
        '<script name="ignored">const second = 2;</script></notebook>'
    )
    with obs.Notebook.from_html(source) as notebook:
        cell, anonymous = notebook.cells
        assert notebook.cells["query"] is cell
        assert (cell.id, cell.index, cell.mode) == (17, 0, "sql")
        assert (cell.source, cell.output, cell.database) == (
            "select 1",
            "rows",
            "var:db",
        )
        assert str(cell.since).startswith("2026-01-02")
        assert cell.pinned and not cell.display
        assert (anonymous.key, anonymous.id > 0) == (None, True)
        with pytest.raises(AttributeError):
            cell.__setattr__("source", "select 2")


@pytest.mark.parametrize(
    ("source", "error", "message"),
    [
        (pathlib.Path("chart.html"), TypeError, "from_file"),
        ("<p>No notebook</p>", ValueError, "no <notebook> element"),
        ("<notebook theme='unknown'></notebook>", ValueError, "Unsupported"),
    ],
)
def test_from_html_rejects_other_inputs(
    source: Any, error: type[Exception], message: str
) -> None:
    with pytest.raises(error, match=message):
        obs.Notebook.from_html(source)
