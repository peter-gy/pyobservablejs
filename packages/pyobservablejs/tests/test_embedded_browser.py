"""The browser environment that cells find in the embedded engine."""

from __future__ import annotations

from typing import Any

import observablejs as obs
import pytest

pytest.importorskip("observablejs._engine")

PIXEL = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAIAAAADCAIAAAA2iEnWAAAAC0lEQVR4nGNg"
    "wAsAAB4AASMXyqAAAAAASUVORK5CYII="
)


def _evaluate(source: str, *, profile: str = "2") -> Any:
    with obs.Notebook.from_observablehq_document(
        {
            "nodes": [{"id": 1, "mode": "js", "value": f"result = {source}"}],
            "resolutions": [
                {"type": "stdlib", "specifier": "stdlib", "value": profile}
            ],
        }
    ) as notebook:
        return notebook.data.using(network=False)["result"].to_python()


def test_the_global_object_is_the_window() -> None:
    assert _evaluate(
        "(window.shared = 1, [window === globalThis, globalThis.shared])"
    ) == [
        True,
        1,
    ]


def test_events_reach_elements_and_bubble() -> None:
    source = """{
      const form = document.createElement("form");
      const input = form.appendChild(document.createElement("input"));
      const seen = [];
      form.addEventListener("input", (event) => seen.push(event instanceof Event));
      input.dispatchEvent(new Event("input", {bubbles: true}));
      return seen;
    }"""
    assert _evaluate(source) == [True]


@pytest.mark.parametrize(
    ("attributes", "value"),
    [
        ("min=3 max=20 step=1", "12"),
        ("min=0 max=10 value=20", "10"),
        ("min=0.02 max=1 step=0.01 value=0.25", "0.25"),
        ("min=1 max=10 step=4 value=6", "5"),
        ("min=0 max=1e-6 step=1e-7 value=5e-7", "5e-7"),
    ],
)
def test_range_inputs_hold_a_valid_step(attributes: str, value: str) -> None:
    source = f"""{{
      const root = document.createElement("div");
      root.innerHTML = `<input type=range {attributes}>`;
      const input = root.firstChild;
      return [input.value, input.checkValidity()];
    }}"""
    assert _evaluate(source) == [value, True]


def test_radio_groups_accept_a_value() -> None:
    source = """{
      const form = document.createElement("form");
      form.innerHTML = "<input type=radio name=x value=1><input type=radio name=x value=2>";
      form.elements.x.value = 2;
      return form.elements.x.value;
    }"""
    assert _evaluate(source) == "2"


def test_named_controls_shadow_the_methods_of_a_form() -> None:
    source = """{
      const form = document.createElement("form");
      const method = typeof form.submit;
      form.innerHTML = "<button name=submit>Go</button>";
      return [method, form.submit.textContent];
    }"""
    assert _evaluate(source) == ["function", "Go"]


def test_scripts_run_in_the_global_scope() -> None:
    source = """{
      const script = document.createElement("script");
      script.src = "data:text/javascript,var fromScript = 41";
      const loaded = new Promise((resolve, reject) => {
        script.onload = resolve;
        script.onerror = reject;
      });
      document.head.append(script);
      await loaded;
      return window.fromScript + 1;
    }"""
    assert _evaluate(source) == 42


def test_scripts_in_markup_stay_inert() -> None:
    source = """{
      const template = document.createElement("template");
      template.innerHTML = "<p><script>window.ran = true</script></p>";
      document.body.append(document.importNode(template.content, true));
      return window.ran === undefined;
    }"""
    assert _evaluate(source) is True


def test_classic_notebooks_require_amd_modules() -> None:
    module = "data:text/javascript,define([],()=>({answer:42}))"
    assert _evaluate(f'(await require("{module}")).answer', profile="1") == 42


def test_images_load_with_their_dimensions() -> None:
    source = f"""new Promise((resolve, reject) => {{
      const image = new Image();
      image.src = "{PIXEL}";
      image.onload = () => resolve([image.naturalWidth, image.naturalHeight]);
      image.onerror = () => reject(new Error("not loaded"));
    }})"""
    assert _evaluate(source) == [2, 3]


def test_canvases_keep_the_pixels_of_rectangles() -> None:
    source = """{
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = 2;
      const context = canvas.getContext("2d");
      context.fillStyle = "steelblue";
      context.fillRect(0, 0, 1, 2);
      const url = canvas.toDataURL();
      return [Array.from(context.getImageData(0, 0, 2, 1).data), url.slice(0, 22)];
    }"""
    assert _evaluate(source) == [
        [70, 130, 180, 255, 0, 0, 0, 0],
        "data:image/png;base64,",
    ]


def test_setting_the_size_of_a_canvas_clears_it() -> None:
    source = """{
      const canvas = document.createElement("canvas");
      const context = canvas.getContext("2d");
      const redraw = () => {
        canvas.width = 4;
        context.scale(2, 2);
        context.fillRect(0, 0, 1, 1);
        return Array.from(context.getImageData(1.5, 0, 2, 1).data);
      };
      redraw();
      return [redraw(), context.getTransform().a];
    }"""
    assert _evaluate(source) == [[0, 0, 0, 255, 0, 0, 0, 0], 2]


@pytest.mark.parametrize(
    "drawing",
    [
        "context.arc(5, 5, 5, 0, 7); context.fill(); context.getImageData(0, 0, 1, 1)",
        "context.clip(); context.fillRect(0, 0, 9, 9); context.getImageData(0, 0, 1, 1)",
        "context.rect(0, 0, 9, 9); context.isPointInPath(1, 1)",
    ],
)
def test_reading_other_drawings_names_the_engine_that_rasterizes(drawing: str) -> None:
    source = f"""{{
      const context = document.createElement("canvas").getContext("2d");
      {drawing};
    }}"""
    with pytest.raises(obs.errors.NotebookError, match="headless Chromium"):
        _evaluate(source)


def test_elements_are_visible_on_a_page_640_pixels_wide() -> None:
    source = """{
      const observe = (Observer) => new Promise((resolve) => {
        new Observer(([entry]) => resolve(entry)).observe(document.body);
      });
      const {isIntersecting} = await observe(IntersectionObserver);
      const {contentRect} = await observe(ResizeObserver);
      return [isIntersecting, contentRect.width];
    }"""
    assert _evaluate(source) == [True, 640]


def test_cells_find_the_elements_that_other_cells_display() -> None:
    with obs.Notebook(
        obs.ojs(
            'heading = Object.assign(document.createElement("h2"), {id: "a", textContent: "A"})'
        ),
        obs.ojs('found = (heading, document.querySelector("h2")?.textContent)'),
    ) as notebook:
        data = notebook.data.using(network=False)
        assert data["found"].to_python() == "A"
        assert notebook.render_html(notebook.cells[0], network=False) == (
            '<h2 id="a">A</h2>'
        )


def test_cells_that_share_an_element_both_render_it() -> None:
    with obs.Notebook(
        obs.ojs('bold = document.createElement("b")'), obs.ojs("same = bold")
    ) as notebook:
        assert notebook.render_html(network=False) == "<b></b>\n<b></b>"


def test_workers_answer_messages_and_report_failures() -> None:
    source = """{
      const start = (code) => new Worker(URL.createObjectURL(new Blob([code])));
      const echo = start("onmessage = ({data}) => postMessage({data, page: typeof document})");
      const answer = await new Promise((resolve) => {
        echo.onmessage = ({data}) => resolve(data);
        echo.postMessage(new Map([["bytes", new Uint8Array([1, 2])]]));
      });
      echo.terminate();
      const broken = start("throw new Error('boom')");
      const failure = await new Promise((resolve) => {
        broken.onerror = ({message}) => resolve(message);
      });
      return [Array.from(answer.data.get("bytes")), answer.page, failure];
    }"""
    assert _evaluate(source) == [[1, 2], "undefined", "Error: boom"]


def test_workers_close_and_survive_unreadable_messages() -> None:
    source = """{
      const worker = new Worker(URL.createObjectURL(new Blob([`
        onmessage = ({data}) => {
          postMessage(new Blob(["x"]));
          postMessage(data);
          if (data === "last") close();
        };
      `])));
      const seen = [];
      const done = new Promise((resolve) => {
        worker.onmessageerror = () => seen.push("error");
        worker.onmessage = ({data}) => {
          seen.push(data);
          if (data === "last") {
            worker.postMessage("late");
            setTimeout(resolve, 100);
          }
        };
      });
      worker.postMessage("first");
      worker.postMessage("last");
      await done;
      return seen;
    }"""
    assert _evaluate(source) == ["error", "first", "error", "last"]


def test_workers_stop_with_their_notebook() -> None:
    source = """{
      new Worker(URL.createObjectURL(new Blob(["while (true) {}"])));
      return "started";
    }"""
    assert _evaluate(source) == "started"


def test_rows_with_repeated_column_names_reach_python() -> None:
    # Arrow describes the rows of such a join with proxies that repeat a key.
    source = """new Proxy({}, {
      ownKeys: () => ["year", "year"],
      get: (_, key) => ({year: 2026, toJSON: () => ({year: 2026})})[key],
      has: (_, key) => key === "year",
      getOwnPropertyDescriptor: () => ({enumerable: true, configurable: true, writable: true})
    })"""
    assert _evaluate(source) == {"year": 2026}


def test_select_state_follows_the_last_choice() -> None:
    source = """(() => {
      const select = document.createElement("select");
      select.multiple = true;
      select.innerHTML = "<option>a<option selected>b";
      const chosen = () => Array.from(select.selectedOptions, ({text}) => text).join("");
      const before = chosen();
      select.options[0].selected = true;
      const checked = select.querySelectorAll("option:checked").length;
      return [before, chosen(), checked, select.selectedIndex];
    })()"""
    assert _evaluate(source) == ["b", "ab", 2, 0]


def test_text_area_keeps_markup_as_text() -> None:
    source = """(() => {
      const template = document.createElement("template");
      template.innerHTML = "<textarea><b>1</b> << 2 &amp; 3</textarea>";
      return template.content.firstChild.value;
    })()"""
    assert _evaluate(source) == "<b>1</b> << 2 & 3"


def test_objects_report_their_interface() -> None:
    source = """[document.createElement("p"), document.createElement("a"), new Event("x"), []]
      .map((value) => Object.prototype.toString.call(value))"""
    assert _evaluate(source) == [
        "[object HTMLParagraphElement]",
        "[object HTMLAnchorElement]",
        "[object Event]",
        "[object Array]",
    ]


def test_page_receives_its_own_messages() -> None:
    source = """new Promise((resolve) => {
      window.addEventListener("message", ({data, source}) => resolve([data, source === window]));
      window.postMessage({n: 1}, "*");
    })"""
    assert _evaluate(source) == [{"n": 1}, True]
