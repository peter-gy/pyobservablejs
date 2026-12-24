from __future__ import annotations

import pathlib

import observablejs as obs
import pytest
from helpers import (
    CommentNodes,
    ScriptTags,
    assert_javascript_import_payloads,
    decode_data_url,
    normalized_source,
    normalized_source_with_embedded_imports,
    notebook_from_html_path,
    script_by_id,
)


def test_from_html_embeds_static_template_and_stdlib_alias_file_attachments(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "templated.csv").write_text("x\n1\n", encoding="utf-8")
    (tmp_path / "aliased.csv").write_text("x\n2\n", encoding="utf-8")
    (tmp_path / "dynamic.csv").write_text("x\n3\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" type="module">
    import {FileAttachment as localFile} from "observablehq:stdlib";
    const name = "dynamic";
    const a = FileAttachment(`templated.csv`).csv();
    const b = localFile("aliased.csv").csv();
    const c = FileAttachment(`${name}.csv`).csv();
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)
    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]

    assert set(widget.state.files) == {"templated.csv", "aliased.csv"}
    assert normalized_source(module_text) == normalized_source(
        """
        import {FileAttachment as localFile} from "observablehq:stdlib";
        const name = "dynamic";
        const a = FileAttachment(`templated.csv`).csv();
        const b = localFile("aliased.csv").csv();
        const c = FileAttachment(`${name}.csv`).csv();
        """
    )
    assert decode_data_url(widget.state.files["templated.csv"]["url"])[1] == b"x\n1\n"
    assert decode_data_url(widget.state.files["aliased.csv"]["url"])[1] == b"x\n2\n"


def test_from_html_embeds_file_databases_of_sql_cells(tmp_path: pathlib.Path) -> None:
    for name in ("chinook.db", "sales.duckdb", "unused.db"):
        (tmp_path / name).write_bytes(name.encode())
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<notebook>
  <script type="application/sql" database="file:./chinook.db">SELECT 1</script>
  <script type="application/sql+view" database="file:sales.duckdb">SELECT 2</script>
  <script type="application/sql" database="var:unused">SELECT 3</script>
  <script type="text/markdown" database="file:unused.db">Text</script>
</notebook>""",
        encoding="utf-8",
    )

    attachments = notebook_from_html_path(notebook).state.files

    assert set(attachments) == {"chinook.db", "sales.duckdb"}
    assert attachments["chinook.db"]["mimeType"] == "application/vnd.sqlite3"
    assert decode_data_url(attachments["sales.duckdb"]["url"])[1] == b"sales.duckdb"


def test_from_html_embeds_attachments_beside_jsx(tmp_path: pathlib.Path) -> None:
    names = [f"{name}.png" for name in ("text", "tag", "void", "nested", "after")]
    for name in (*names, "quoted.png", "comment.png"):
        (tmp_path / name).write_bytes(b"png")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<notebook><script type="text/x-tsx">
const text = <p>Don't stop {name}'s {FileAttachment("text.png").href}</p>;
const tag = <b>1</b>, logo = FileAttachment("tag.png");
const rule = <hr title="a" />, icon = FileAttachment("void.png");
const nested = <ul>{rows.map((d) => <li>{d}/{FileAttachment("nested.png").href}</li>)}</ul>;
const skipped = 'FileAttachment("quoted.png")'; // FileAttachment("comment.png")
const after = FileAttachment("./after.png");
</script></notebook>""",
        encoding="utf-8",
    )

    assert set(notebook_from_html_path(notebook).state.files) == set(names)


def test_from_html_embeds_attachments_after_crlf_line_continuations(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "x.csv").write_text("x", encoding="utf-8")
    source = (
        "<notebook><script>const s = 'a \\\r\nb'; "
        'const f = FileAttachment("x.csv");</script></notebook>'
    )

    notebook = obs.Notebook.from_html(source, base_path=tmp_path)

    assert list(notebook.files) == ["x.csv"]


def test_file_records_infer_their_database_type() -> None:
    notebook = obs.Notebook(
        files={
            "chinook.db": {"url": "https://e.test/chinook"},
            "other.db": {"url": "https://e.test/other", "mimeType": "text/plain"},
        }
    )

    assert notebook.files["chinook.db"].mime_type == "application/vnd.sqlite3"
    assert notebook.files["other.db"].mime_type == "text/plain"


def test_files_identify_attachments_by_normalized_path() -> None:
    notebook = obs.Notebook(
        obs.js('const rows = FileAttachment("data/../rows.csv").csv();'),
        files={"./rows.csv": "data:text/csv,x", "https://e.test/a//b": "data:,y"},
    )

    assert list(notebook.files) == ["rows.csv", "https://e.test/a//b"]
    assert notebook.files["./rows.csv"].name == "rows.csv"
    assert notebook.files.aio["data/../rows.csv"].name == "rows.csv"
    sources = notebook.data["rows"].sources
    assert sources is not None
    assert [(source.name, source.url) for source in sources] == [
        ("rows.csv", "data:text/csv,x")
    ]
    with pytest.raises(ValueError, match="attachment 'rows.csv' more than once"):
        obs.Notebook(files={"rows.csv": "data:,x", "./rows.csv": "data:,y"})


def test_from_html_embeds_only_bare_file_attachment_calls(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "data.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (tmp_path / "secret.csv").write_text("x,y\n9,9\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" type="module">
    obj.FileAttachment("secret.csv");
    obj?.FileAttachment("secret.csv");
    this.#FileAttachment("secret.csv");
    $FileAttachment("secret.csv");
    FileAttachment("data.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)
    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]

    assert set(widget.state.files) == {"data.csv"}
    assert normalized_source(module_text) == normalized_source(
        """
        obj.FileAttachment("secret.csv");
        obj?.FileAttachment("secret.csv");
        this.#FileAttachment("secret.csv");
        $FileAttachment("secret.csv");
        FileAttachment("data.csv");
        """
    )
    assert decode_data_url(widget.state.files["data.csv"]["url"])[1] == b"x,y\n1,2\n"


@pytest.mark.parametrize(
    ("script_type", "body"),
    [
        (
            "text/markdown",
            'Prose mentioning FileAttachment("secret.csv") must not embed it.',
        ),
        ("module", '// FileAttachment("secret.csv")'),
        ("module", "const literal = 'FileAttachment(\"secret.csv\")';"),
        ("module", r'const attachmentPattern = /FileAttachment\("secret.csv"\)/;'),
        ("module", r'function pattern() { return /FileAttachment\("secret.csv"\)/; }'),
        (
            "module",
            r'function sameLine() { const s = "//"; return /FileAttachment\("secret.csv"\)/; }',
        ),
        ("module", r'function fail() { throw /FileAttachment\("secret.csv"\)/; }'),
        (
            "module",
            r'function blockComment() { return /* c */ /FileAttachment\("secret.csv"\)/; }',
        ),
        (
            "module",
            'function lineComment() { throw // c\n  /FileAttachment\\("secret.csv"\\)/; }',
        ),
        ("module", 'if (false) /FileAttachment("secret.csv")/.test("x");'),
        ("module", 'while (false) /FileAttachment("secret.csv")/.test("x");'),
        ("module", 'for (; false;) /FileAttachment("secret.csv")/.test("x");'),
        ("module", 'with ({}) /FileAttachment("secret.csv")/.test("x");'),
        (
            "module",
            'async function f(xs) {\n  for await (const x of xs) /FileAttachment("secret.csv")/.test(x);\n}',
        ),
        (
            "module",
            r'if (false) {} else /FileAttachment\("secret.csv"\)/.test("x");',
        ),
        ("module", r'do /FileAttachment\("secret.csv"\)/.test("x"); while (false);'),
        ("module", r'for (const x of /FileAttachment\("secret.csv"\)/) {}'),
        ("module", r'if ("x" in /FileAttachment\("secret.csv"\)/) {}'),
        ("module", r'if ("x" instanceof /FileAttachment\("secret.csv"\)/) {}'),
    ],
)
def test_from_html_embeds_only_executable_file_attachments(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
    script_type: str,
    body: str,
) -> None:
    (tmp_path / "image.csv").write_text("name\nplot\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (tmp_path / "secret.csv").write_text("x,y\n9,9\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        f"""<!doctype html>
<notebook>
  <script id="1" type="{script_type}">
{body}
  </script>
  <script id="2" type="module">
    const image = html`<img src=${{FileAttachment("image.csv").url()}}>`;
    const points = FileAttachment("points.csv").csv();
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)
    ignored_text = script_by_id(script_tags(widget.to_html()), "1")["text"]
    module_text = script_by_id(script_tags(widget.to_html()), "2")["text"]

    assert set(widget.state.files) == {"image.csv", "points.csv"}
    assert normalized_source(ignored_text) == normalized_source(body)
    assert normalized_source(module_text) == normalized_source(
        """
        const image = html`<img src=${FileAttachment("image.csv").url()}>`;
        const points = FileAttachment("points.csv").csv();
        """
    )
    assert decode_data_url(widget.state.files["image.csv"]["url"])[1] == b"name\nplot\n"
    mime_type, payload = decode_data_url(widget.state.files["points.csv"]["url"])
    assert mime_type == "text/csv"
    assert payload == b"x,y\n1,2\n"


@pytest.mark.parametrize(
    "body",
    [
        'promise.catch(handler) / FileAttachment("data.csv").size;',
        'obj.return / FileAttachment("data.csv").size;',
        'obj.await / FileAttachment("data.csv").size;',
        'this.#return / FileAttachment("data.csv").size;',
        'this.#catch(handler) / FileAttachment("data.csv").size;',
    ],
)
def test_from_html_discovers_file_attachments_after_member_expression_division(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
    body: str,
) -> None:
    (tmp_path / "data.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        f"""<!doctype html>
<notebook>
  <script id="1" type="module">
    {body}
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)
    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]

    assert set(widget.state.files) == {"data.csv"}
    assert module_text.strip() == body
    assert decode_data_url(widget.state.files["data.csv"]["url"])[1] == b"x,y\n1,2\n"


def test_from_html_respects_unquoted_script_types(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "helper.js").write_text("export const value = 1;\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    (tmp_path / "secret.csv").write_text("x,y\n9,9\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" type=text/markdown>
    import "./helper.js"
    FileAttachment("secret.csv")
  </script>
  <script id="2" type=module>
    import "./helper.js";
    FileAttachment("points.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    scripts = script_tags(widget.to_html())
    markdown_script = script_by_id(scripts, "1")
    module_script = script_by_id(scripts, "2")
    markdown_text = markdown_script["text"]
    module_text = module_script["text"]
    assert markdown_script["attrs"].get("type") == "text/markdown"
    assert module_script["attrs"].get("type") == "module"
    assert normalized_source(markdown_text) == normalized_source(
        """
        import "./helper.js"
        FileAttachment("secret.csv")
        """
    )
    assert_javascript_import_payloads(
        module_text,
        [("import", b"export const value = 1;\n", (), ())],
    )
    assert normalized_source_with_embedded_imports(module_text) == normalized_source(
        """
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert set(widget.state.files) == {"points.csv"}


def test_from_html_ignores_data_type_when_script_type_is_absent(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "first.js").write_text("export const first = 1;\n", encoding="utf-8")
    (tmp_path / "second.js").write_text("export const second = 2;\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" data-type="text/markdown">
    import "./first.js";
    FileAttachment("points.csv");
  </script>
  <script id="2" data-note=" type=text/markdown ">
    import "./second.js";
    FileAttachment("points.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    scripts = script_tags(widget.to_html())
    first_text = script_by_id(scripts, "1")["text"]
    second_text = script_by_id(scripts, "2")["text"]
    assert_javascript_import_payloads(
        first_text,
        [("import", b"export const first = 1;\n", (), ())],
    )
    assert_javascript_import_payloads(
        second_text,
        [("import", b"export const second = 2;\n", (), ())],
    )
    assert normalized_source_with_embedded_imports(first_text) == normalized_source(
        """
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert normalized_source_with_embedded_imports(second_text) == normalized_source(
        """
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert set(widget.state.files) == {"points.csv"}


def test_from_html_handles_gt_in_script_attribute_values(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "helper.js").write_text("export const value = 1;\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" data-note=">">
    import "./helper.js";
    FileAttachment("points.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    script = script_by_id(script_tags(widget.to_html()), "1")
    module_text = script["text"]
    assert script["attrs"].get("data-note") == ">"
    assert_javascript_import_payloads(
        module_text,
        [("import", b"export const value = 1;\n", (), ())],
    )
    assert normalized_source_with_embedded_imports(module_text) == normalized_source(
        """
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert set(widget.state.files) == {"points.csv"}


def test_from_html_ignores_scripts_outside_notebook(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
    all_script_tags: ScriptTags,
) -> None:
    (tmp_path / "outside-helper.js").write_text(
        "export const outside = 1;\n", encoding="utf-8"
    )
    (tmp_path / "inside-helper.js").write_text(
        "export const inside = 1;\n", encoding="utf-8"
    )
    (tmp_path / "secret.csv").write_text("x,y\n9,9\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<script type="module">
  import "./outside-helper.js";
  FileAttachment("secret.csv");
</script>
<notebook>
  <script id="1" type="text/markdown">
    import "./inside-helper.js";
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)
    rendered = widget.to_html()
    scripts = script_tags(rendered)
    outside_scripts = [
        script
        for script in all_script_tags(rendered)
        if script["attrs"].get("id") is None
    ]
    notebook_script = script_by_id(scripts, "1")

    assert widget.state.files == {}
    assert len(widget.cells) == 1
    assert len(outside_scripts) == 1
    assert normalized_source(outside_scripts[0]["text"]) == normalized_source(
        """
        import "./outside-helper.js";
        FileAttachment("secret.csv");
        """
    )
    assert [script["attrs"].get("id") for script in scripts] == ["1"]
    assert notebook_script["attrs"].get("type") == "text/markdown"
    assert normalized_source(notebook_script["text"]) == normalized_source(
        """
        import "./inside-helper.js";
        """
    )


def test_from_html_ignores_script_tags_inside_html_comments(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
    comment_nodes: CommentNodes,
) -> None:
    (tmp_path / "helper.js").write_text("export const value = 1;\n", encoding="utf-8")
    (tmp_path / "secret.csv").write_text("x,y\n9,9\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <!--
  <script id="commented" type="module">
    import "./helper.js";
    FileAttachment("secret.csv");
  </script>
  -->
  <script id="real">
    const value = 1;
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)
    rendered = widget.to_html()
    scripts = script_tags(rendered)
    comments = comment_nodes(rendered)
    real_script = script_by_id(scripts, "real")

    assert widget.state.files == {}
    assert len(widget.cells) == 1
    assert [script["attrs"].get("id") for script in scripts] == ["real"]
    assert real_script["text"].strip() == "const value = 1;"
    ignored_comment = next(
        comment for comment in comments if 'id="commented"' in comment
    )
    assert normalized_source(ignored_comment) == normalized_source(
        """
        <script id="commented" type="module">
          import "./helper.js";
          FileAttachment("secret.csv");
        </script>
        """
    )


def test_from_html_ignores_longer_closing_tag_prefixes(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "helper.js").write_text("export const value = 1;\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1">
    const tag = "</scripture>";
    import "./helper.js";
    FileAttachment("points.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]
    assert_javascript_import_payloads(
        module_text,
        [("import", b"export const value = 1;\n", (), ())],
    )
    assert normalized_source_with_embedded_imports(module_text) == normalized_source(
        """
        const tag = "</scripture>";
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert set(widget.state.files) == {"points.csv"}


def test_from_html_ignores_notebook_close_text_inside_script(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "helper.js").write_text("export const value = 1;\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1">
    const tag = "</notebook>";
    import "./helper.js";
    FileAttachment("points.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]
    assert_javascript_import_payloads(
        module_text,
        [("import", b"export const value = 1;\n", (), ())],
    )
    assert normalized_source_with_embedded_imports(module_text) == normalized_source(
        """
        const tag = "</notebook>";
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert set(widget.state.files) == {"points.csv"}


def test_from_html_treats_unknown_script_type_as_javascript(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "helper.js").write_text("export const value = 1;\n", encoding="utf-8")
    (tmp_path / "points.csv").write_text("x,y\n1,2\n", encoding="utf-8")
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" type="text/custom">
    import "./helper.js";
    FileAttachment("points.csv");
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    assert [cell.mode for cell in widget.cells] == ["js"]
    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]
    assert_javascript_import_payloads(
        module_text,
        [("import", b"export const value = 1;\n", (), ())],
    )
    assert normalized_source_with_embedded_imports(module_text) == normalized_source(
        """
        import "<embedded>";
        FileAttachment("points.csv");
        """
    )
    assert set(widget.state.files) == {"points.csv"}


def test_from_html_rewrites_minified_static_imports(
    tmp_path: pathlib.Path,
    script_tags: ScriptTags,
) -> None:
    (tmp_path / "import-helper.js").write_text(
        "export const value = 1;\n", encoding="utf-8"
    )
    (tmp_path / "export-helper.js").write_text(
        "export const value = 2;\n", encoding="utf-8"
    )
    notebook = tmp_path / "example.html"
    notebook.write_text(
        """<!doctype html>
<notebook>
  <script id="1" type="module">
    import{value}from"./import-helper.js";
    export{value}from"./export-helper.js";
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    widget = notebook_from_html_path(notebook)

    module_text = script_by_id(script_tags(widget.to_html()), "1")["text"]
    assert_javascript_import_payloads(
        module_text,
        [
            ("import", b"export const value = 1;\n", ("value",), ()),
            ("export", b"export const value = 2;\n", (), ("value",)),
        ],
    )


def test_from_file_embeds_local_files_and_reads_the_title(
    tmp_path: pathlib.Path,
) -> None:
    (tmp_path / "rows.csv").write_text("x\n1\n", encoding="utf-8")
    (tmp_path / "factor.js").write_text("export const factor = 3;", encoding="utf-8")
    path = tmp_path / "report.html"
    path.write_text(
        """<!doctype html>
<notebook theme="ink">
  <title>Quarterly  report &amp; notes</title>
  <script id="1" type="module">
    import {factor} from "./factor.js";
    const rows = await FileAttachment("rows.csv").csv({typed: true});
    const scaled = rows.map(({x}) => x * factor);
  </script>
</notebook>
""",
        encoding="utf-8",
    )

    with obs.Notebook.from_file(str(path), files={"extra.txt": "data:,x"}) as notebook:
        assert notebook.title == "Quarterly report & notes"
        assert notebook.theme == "ink"
        assert list(notebook.files) == ["rows.csv", "extra.txt"]
        assert notebook.data["scaled"].to_python() == [3]
        copy = obs.Notebook.from_html(notebook.to_html(), files=notebook.state.files)
        assert copy.data["scaled"].to_python() == [3]
        copy.close()


def test_from_html_without_a_base_path_leaves_references_alone(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "rows.csv").write_text("x\n1\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    source = '<notebook><script>FileAttachment("rows.csv").csv()</script></notebook>'
    notebook = obs.Notebook.from_html(source)
    assert notebook.to_html() == source
    assert list(notebook.files) == []
    assert notebook.cells[0].files == ("rows.csv",)


def test_from_html_requires_a_notebook_element() -> None:
    with pytest.raises(ValueError, match=r"Notebook\.from_file"):
        obs.Notebook.from_html("report.html")
