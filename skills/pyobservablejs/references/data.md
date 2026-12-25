# Read values, dependencies, and files

Data names are JavaScript variables. Cell keys identify cells. A reference selects
a value, and a conversion evaluates and returns it.

```python
list(notebook.data)  # variable names
notebook.data["sales"].to_polars()
notebook.data["sales"].select("category", "value")[:1000].to_polars()
notebook.data["config"]["colors"][0].to_python()  # nested value
notebook.cells["chart"].data.describe()  # value of a cell
```

Conversions are `to_python()`, `to_polars()`, `to_pandas()`, and `to_arrow()`.
Install the target library, and PyArrow for pandas. The selection applies before
data moves to Python, so bound large reads with `select()` and a row slice. A
conversion returns the complete value or raises. `Map` results, such as those of
`d3.rollup()`, become dictionaries.

An unknown name raises `KeyError` and names the closest match, or tells where the
value lives. A rendered element has no Python value. Use
`notebook.render_html("chart")` for its markup.

## Choose where to evaluate

| Need                                                | Use                                                     |
| --------------------------------------------------- | ------------------------------------------------------- |
| A script, test, or service                          | `notebook.data`                                         |
| WebGL, layout, or the pixels of a canvas            | `notebook.data.using(engine="chromium")`                |
| No network, or selected hosts                       | `notebook.data.using(network=False)` or a list of hosts |
| Current browser inputs, or a host with a pure wheel | `view.data`                                             |

`notebook.data` runs in the V8 engine of the native wheels. In Pyodide, notebooks
open and analyze, and `notebook.data` and rendering raise `ImportError`. Read
`view.data` there. On other platforms without a native wheel, only notebooks written
in Python work, in views.
Chromium needs `pyobservablejs[chromium]`. Close the notebook, or use it as a
context manager, to stop its engines. `notebook.data.aio` and `notebook.files.aio`
have awaitable conversions.

## Read from a displayed view

```python
rows = await view.data["sales"][:10].to_python()
frame = await view.data["sales"].to_polars()
```

Reads cover the displayed cells and their dependencies and work with
`capture_state=False`. In Jupyter, await them after display. In marimo, start an
async task and let the executing cell finish, as described in [hosts.md](hosts.md).

`view.state.values` holds bounded previews of the displayed cells, and
`view.datasets` describes the evaluated datasets. Both follow the browser through
traitlets.

## Discover datasets

```python
catalog = notebook.data.discover()  # await view.data.discover() for a view
for dataset in catalog.datasets:
    print(dataset.name, dataset.describe().schema)
```

A failed cell adds to `catalog.errors` and leaves other datasets readable. Check
`catalog.pending` for unfinished cells. Discovered references are pinned to the
value that was found and reject stale reads. Use `notebook.data[name]` for the
latest value.

`describe()` reports kind, columns, row count, and whether the schema is native or
sampled. A sampled schema can miss types of later rows. `reference.sources` lists
the attachments and literal URLs in the source of the producing cells. It does not
prove that they were fetched.

## Follow dependencies

```python
chart = notebook.cells["chart"]
chart.source, chart.references, chart.error
chart.upstream(), chart.downstream(transitive=False)
chart.imports, chart.files, chart.urls, chart.databases
notebook.graph.external_references  # builtins and Python variables
notebook.graph.to_mermaid()
```

This analysis evaluates nothing. `view.graph` covers the cells that one view
evaluates.

## Read files

```python
notebook.files["sales.csv"].to_polars()
notebook.files["legacy.csv"].to_polars(encoding="mac_roman")
notebook.files["config.json"].to_python()
raw = notebook.files["sales.csv"].read_bytes()
raw = await view.files["sales.csv"].read_bytes()  # through the browser
```

`notebook.files` lists registered attachments and needs no engine. Pass `format=`
when name, media type, and content leave the format open. Text files are UTF-8
unless `encoding=` names another Python codec. For other parser options, pass
`read_bytes()` to the dataframe library.
