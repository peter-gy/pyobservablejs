# Author and operate notebook views

Use [SKILL.md](../SKILL.md) for the starter chart,
[hosts.md](hosts.md) for execution, [diagnose.md](diagnose.md) for failures, and
[data.md](data.md) for source and dataset access.

## Add a browser control

```python
import observablejs as obs

controls = obs.Notebook(
    obs.ojs(
        'viewof threshold = Inputs.range([0, 1], {value: 0.5, step: 0.1, label: "Threshold"})',
        key="control",
    ),
    obs.js(
        "const doubled = threshold * 2; display(html`<strong>${doubled}</strong>`);",
        key="summary",
    ),
)
control_view = controls.view("control")
summary_view = controls.view("summary")
```

Display both views with `display(control_view, summary_view)` in Jupyter or
`mo.hstack([control_view, summary_view])` in marimo. [Observable Inputs](https://observablehq.com/@observablehq/inputs)
provides the control and needs browser module access. The views share the
named `threshold` input. The focused summary view evaluates its hidden control
dependency. Its captured `doubled` starts at `1`.

`obs.js` uses `view(control)` for a reactive input. `obs.ojs` uses `viewof name`.
Use the cell language deliberately. A returned input DOM node alone does not
establish the intended reactive variable in a program cell.

## Change values or restore authored computation

For the starter chart:

```python
notebook.variables["minimum"] = 5
```

Checkpoint the existing view using the host-appropriate workflow, then check
that `rowCount` changed from `2` to `1`. Patches update the live runtime.
DataFrames are serialized to rows. Keep large stable data in attachments when
frequent scalar updates would otherwise carry that data repeatedly.

`notebook.variables` is a mutable mapping. Send values that belong together in one
`notebook.variables.update(a=1, b=2)`, so no cell runs with a mixture. Assigning a
mapping to `notebook.variables` replaces every Python value and restarts
evaluation. Deleting a name returns it to the cell that defines it:

```python
model = obs.Notebook(
    obs.ojs("minimum = 0", key="default_minimum"),
    variables={"minimum": 5},
)
del model.variables["minimum"]
```

A view displayed afterwards evaluates `minimum` as `0`. Setting a Python value
clears the shared browser value of that name. Browser interaction can then publish
new values. `notebook.state` and `view.state` are read-only snapshots.

## Compose and style

Create another view to place the same output in another host location:

```python
second_chart = notebook.view("chart")
notebook.theme = {"light": "air", "dark": "ink"}
```

Each view owns its runtime, selected results, and diagnostics. Closing one view
leaves siblings active. Recheck each view whose output matters after changes.
Per-view nondeterministic or DOM state can differ even with shared inputs.

Use `show_pinned_source=True` when constructing a notebook if the source should
be visible. An authored cell can set `pinned=True` to opt into that source panel
and `display=False` to suppress implicit output while retaining evaluation.
Use `help(obs.Cell)` and `obs.NOTEBOOK_THEMES` for the installed options.

## Load a local attachment

Given `data/rows.csv` containing columns `category` and `value`:

```python
from pathlib import Path

files_notebook = obs.Notebook(
    obs.ojs('rows = FileAttachment("rows.csv").csv({typed: true})', key="rows"),
    obs.js(
        'display(Plot.barY(rows, {x: "category", y: "value"}).plot());', key="chart"
    ),
    files={"rows.csv": "rows.csv"},
    base_path=Path("data"),
)
files_view = files_notebook.view("chart")
```

Local bytes are captured at construction. Reconstruct the notebook to read a
changed file. `base_path` resolves relative paths, not an access restriction.
Use typed parsing when numbers/dates should be inferred, and explicit parsing
or transformations when lexical strings such as identifiers must be preserved.
URL-backed attachments are fetched by the browser and need network permission.

Attachment names are paths relative to the notebook. `./rows.csv` and `rows.csv`
identify one file, listed as `rows.csv` in `notebook.files`.

## Query a database

```python
tracks_notebook = obs.Notebook(
    obs.sql(
        "SELECT name, seconds FROM tracks WHERE seconds >= ${minimum}",
        key="tracks",
        output="tracks",
        database="file:tracks.db",
    ),
    files={"tracks.db": "tracks.db"},
    variables={"minimum": 120},
)
```

`file:<name>` opens a SQLite or DuckDB attachment. The default `var:db` runs
DuckDB over every attachment, as in `SELECT * FROM 'rows.csv'`. `var:<name>` uses a
client defined in JavaScript. `output` names the result for other cells.
SQLite works with every engine. DuckDB needs a displayed view or
`notebook.data.using(engine="chromium")`. Clients load from `esm.sh`.

## Render React components

```python
counter = obs.Notebook(
    obs.tsx(
        """
        function Counter({step}: {step: number}) {
          const [total, setTotal] = React.useState(0);
          return <button onClick={() => setTotal(total + step)}>Total {total}</button>;
        }
        """,
        key="counter",
    ),
    obs.tsx("<Counter step={step} />", key="button"),
    variables={"step": 1},
)
```

A program cell declares components, and an expression cell renders an element.
Components keep their state when Python updates a referenced variable. Publish a
value for Python from a separate cell, since component state stays in the browser.

## Import Notebook Kit HTML

```python
imported = obs.Notebook.from_file("notebooks/report.html")
```

This embeds the local files that the document names in literal `FileAttachment`
calls and `file:` databases, and its relative JavaScript modules. For HTML text,
use `obs.Notebook.from_html(source, base_path=directory)`, or omit `base_path` to
leave the references alone. Remote dependencies can still require the network.
The notebook keeps the title, theme, and runtime profile of the document. Treat
imported HTML and its dependencies as executable code with the host page's
privileges.

## Supply notebooks that cells import

```python
rates = obs.Notebook(obs.js("const vat = 0.2;", key="vat"))
prices = obs.Notebook(
    obs.js(
        'import {vat} from "observable:@shop/rates";\nconst gross = 100 * (1 + vat);',
        key="gross",
    ),
    imports={"@shop/rates": rates},
)
```

Views, headless reads, and rendering use the supplied notebook. `obs.js` cells need
the `observable:` prefix, and `obs.ojs` cells use the bare name. Other specifiers
load from ObservableHQ. Python variables of the supplied notebook are not
transferred, so define shared values in its cells.

## Reuse an ObservableHQ notebook or saved document

```python
imported = obs.Notebook.from_observablehq("@d3/bar-chart", timeout=10)
```

This fetches the source model from a public Observable page in Python. The
displayed browser view then resolves notebook modules and attachments. Inspect `imported.cells`
before choosing a selection. Use canonical handles for anonymous cells.

For an already loaded document mapping:

```python
imported = obs.Notebook.from_observablehq_document(document)
```

Read JSON or compressed dataset storage with the data tooling appropriate to
that storage, then supply the document mapping. Preserve `id`, `version`, and
`resolutions` to retain import provenance and declared dependency pins.
`source_document` holds the original record, while `cells` describe the
prepared Notebook Kit form.
Keep corpus samples and diagnostics in the user's designated artifact location.

## Export and finish

```python
source = notebook.to_html()  # definition, for from_html()
page = notebook.render_html("chart")  # evaluated markup
image = notebook.render_png("chart", scale=2)  # needs pyobservablejs[chromium]
view.close()
notebook.close()
```

`to_html()` contains the definition. Keep Python inputs and attachment bytes
separately when the file must reproduce the live chart. `render_html()` returns
static markup without the notebook's stylesheet.

Cancel unfinished browser requests before closing their view.
