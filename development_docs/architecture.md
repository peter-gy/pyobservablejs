# Architecture

`@pyobservablejs/runtime` mounts notebook source into a browser element.
`@pyobservablejs/widget` connects that mount to Python through
[anywidget](https://anywidget.dev/), the browser component protocol used by
marimo and Jupyter. Python owns authoring, source acquisition, controller
lifecycle, and validation of synchronized state. The runtime owns source interpretation,
compilation, module resolution, evaluation, and browser resources.

The same runtime powers the widget and the
[standalone TypeScript API](../packages/runtime/README.md). Dependency arrows
point from each consumer to the package it imports:

```mermaid
flowchart LR
  app["TypeScript application"] --> runtime["@pyobservablejs/runtime"]
  python["@pyobservablejs/python<br/>browser bundle"] --> widget["@pyobservablejs/widget"]
  widget --> runtime
  runtime --> kit["Observable Notebook Kit"]
  runtime --> observable["Observable Runtime"]
  kit --> observable
```

[Notebook Kit](https://github.com/observablehq/notebook-kit) supplies the
notebook format, cell transpilation, display observers, and standard library.
[Observable Runtime](https://github.com/observablehq/runtime) evaluates the
reactive dependency graph. The runtime package composes these into an isolated
mount with selection, native values, DOM, styles, and disposal.

## Browser runtime

`mountNotebook(element, source, options)` accepts Notebook Kit HTML or a
`NotebookSpec`. Each call owns one Observable runtime and one DOM lifecycle.
It normalizes and analyzes the notebook, includes the selected cells and their
dependencies, installs styles in the owning document or shadow root, and starts
evaluation.

Notebook Kit renders displayed React elements into roots that it keeps across
evaluations, which preserves component state. `cell-renderer.ts` unmounts them when
a render attempt ends. React commits after a cell settles, and Notebook Kit loads
Inputs before it inserts a SQL table. `displays.ts` waits for both before `ready()`
resolves. HTML reads and PNG capture rely on that checkpoint.

Injected variables are native JavaScript values. Functions, dates, collections,
promises, and DOM objects retain their identities. Variable patches update the
live runtime. Replacement rebuilds evaluation so released names return to their
authored definitions. Source analysis and selection remain fixed for the mount.

`MountedNotebook.state` and `onState` expose evaluation revisions, pending state,
cell results, errors, and the dependency graph. Snapshot records and graph
collections are read-only. Values inside results retain caller-owned native
identities. Each mount tracks attempts and observer generations to reject stale
callbacks. These guarantees also apply to a standalone TypeScript consumer.

Named `viewof` inputs publish native values through `onInput`. `setInputs`
applies values to controls and recomputes their dependents. The runtime marks
programmatic events so they do not become another interaction callback.

The root entry point exposes the mount and its contract types.
`@pyobservablejs/runtime/values` provides native value classification and
comparison for adapters. Python value tags and serialization belong to the
protocol package.

## Inspection and data access

`@pyobservablejs/runtime/inspect` is the built Node entry point for static
inspection. It reuses the same Notebook Kit analysis as mounting and returns
source, imports, attachment references, and graph metadata. Notebook
specifications can be inspected in Node. HTML parsing requires a host-provided
DOM parser.

Each mount retains a native value inventory for its evaluated cells. Named,
anonymous, and hidden dependency values have independent revisions. This
inventory powers dataset discovery and explicit reads, independently of preview
capture. Pending reads subscribe to their selected value; discovery waits on a
shared pending count instead of registering one reader per value. Reset and
input epochs invalidate outstanding reads. Cell and name indexes keep lookup,
invalidation, and failure settlement local to the matching values. Reading a value preserves native identity by default. Dataset
projection and Arrow encoding belong to `datasets.ts` and `arrow.ts`. Row-backed
Arrow exports capture projected columns directly before loading Arrow, avoiding
an intermediate array of reconstructed row objects. Known column projections
do not enumerate unrelated columns across the entire dataset.
Row reads from native Arrow tables acquire each column vector once per read,
including across record-batch boundaries. Stored row properties are read directly
from their descriptors; only Arrow row proxies need protocol-based property access.

An HTML read selects a cell and returns everything that it displays. Mounted
notebooks serialize the rendered output. Headless evaluation records the displayed
values of each cell, and `displayHtml` in `displays.ts` renders them with the same
Notebook Kit rules and React's static renderer.

The widget's `requests.ts` binds these operations to core anywidget custom
messages for full reads. Static inspection and current dataset descriptors use
separate synchronized traits, so source is sent once per render and catalog
updates carry metadata. The `_inspection` trait carries the analysis and the
render generation. Its first valid report fills `Notebook._analysis_cache`, which
`cells`, `graph`, and `view.graph` read. The read channel routes generations
and cancellations and sends Arrow IPC as binary buffers. Python `_requests.py`
owns pending reads and timeouts and observes the synchronized generation.
`_analysis.py` decodes static analysis onto cell handles, `_datasets.py` decodes
dataset descriptions and read payloads, and `_wire.py` checks their shapes.

An explicit read either returns the requested representation or fails.
Reactive preview serialization retains its separate size budget. Original
Observable records remain available through `Notebook.source_document`, while
prepared source and compiled metadata describe the executed notebook.

## Widget adapter

The widget resolves the session referenced by its view model, validates traits,
decodes Python values, and calls `mountNotebook`. Model changes either invoke a
mount method or replace the mount when its source, selection, attachments, or
runtime options change.

`protocol/src/values.ts` owns the Python wire codec shared by the widget and engine. `ReadbackPublisher` serializes
native runtime results and publishes the cells that changed with a revisioned
`_readback` mapping that names their versions. It owns transport revisions and
generation guards across remounts. Serialization failures become cell errors at
this boundary.

Shared named inputs travel through the session's `_view_values` trait. The
adapter publishes values that can round-trip through the codec and applies
received values with `setInputs`. Other interaction values remain local to
their mount. Readback stays on the originating view model, keeping marimo
reactivity scoped to that view.

See [View composition](view-composition.md) for the model, selection,
synchronization, and teardown paths.

## Python controller and views

`Notebook` is the public [traitlets](https://traitlets.readthedocs.io/)
controller. Traitlets provides validated attributes and change notifications.
The package imports the widget stack in the first `view()`, so evaluation without a
view loads neither ipywidgets nor IPython.
The controller owns the prepared definition, canonical cell handles, variables,
attachment records, theme, and detached `NotebookState`.

`_NotebookSession` is its private anywidget transport model. It carries the
definition and controller values to each view. `NotebookView` is the renderable
model and owns a detached Python `ViewState` populated from its browser mount.

`Notebook.view(*selectors)` resolves key strings, keyed authored cells, or
same-owner `NotebookCell` handles. Each call creates an independent view model
and mount. A composite selection evaluates its cells together. Closing one
view leaves sibling views and the controller alive. Closing the controller
closes every tracked view and its private session. Displaying a `Notebook` calls
`view()` through `_repr_mimebundle_` in Jupyter and `_display_` in marimo, so each
output owns its view model.

Python accepts a strictly newer transport revision, validates the complete wire
shape, and replaces `NotebookView.state` once. `capture_state=False` keeps the
initial Python state while rendering and input synchronization continue.

## Source imports and runtime profiles

The source path has one owner for each transition:

| Transition                                                          | Owner                                              |
| ------------------------------------------------------------------- | -------------------------------------------------- |
| Fetch a public notebook record from the ObservableHQ document API   | Python `_observable_fetch.py`                      |
| Convert classic nodes or native cells into Notebook Kit HTML        | Python `_observable_model.py` adapter              |
| Read profile, source identity, and dependency resolutions from HTML | Runtime `source.ts`                                |
| Parse and compile cell languages                                    | Observable Notebook Kit through runtime `graph.ts` |
| Lower notebook imports in modern JavaScript or TypeScript cells     | Runtime `notebook-imports.ts`                      |
| Resolve revisions, cache source, and define native modules          | Runtime `modules.ts` and `module-definition.ts`    |
| Supply or fetch dependency source                                   | Python `_imports.py`                               |
| Request dependency source over the widget comm                      | Widget `imports.ts` and Python `_imports.py`       |

Python performs the first two transitions before a browser exists because the
public controller exposes canonical cell handles synchronously and retains the
original source document. The adapter produces Notebook Kit HTML and does not
compile or evaluate JavaScript. Two source rules therefore exist in both
languages. Python `_cell_ids.py` derives the ids that Notebook Kit gives to cells
without one, and Python `_files.py` and runtime `attachment-info.ts` normalize
attachment names. The same runtime module loader is available to
standalone TypeScript callers through `resolveNotebook`.

Python `from_html` retains Notebook Kit HTML. With a `base_path`, `_files.py`
registers referenced local files as data URL records and embeds local JavaScript
modules in the source. `from_file` reads the document and passes its directory.

`NotebookModel.imports` holds supplied notebooks by reference, including the
imports of those notebooks. Each widget session and engine owns a `NotebookImports`,
which answers source requests: first the exact reference, then the specifiers that
Observable documents pin to it, then those names without a revision. Remaining references
load from the document API when the network policy allows its host.

`from_observablehq` reads `https://api.observablehq.com/document/<notebook>`, the
record Notebook Kit's `notebooks download` command converts. Notebook pages on
observablehq.com sit behind a browser challenge. `_observable_fetch.py` verifies
the requested notebook id and revision. Records label every kind of JavaScript
cell `js` and list the lost languages as `unsupported_mode` resolutions. Python
records them as `modes` in the origin, and `restoreLanguages` in runtime
`languages.ts` assigns each cell the language that its syntax needs. Python reads
the result from analysis. The adapter drops agent messages, which hold prose.

The controller model distinguishes classic `nodes` from native `cells` or
`body.cells`. `_observable_legacy.py` lowers each classic table, chart, SQL, and
code node to one cell, with the calls that ObservableHQ compiles it to. Classic
`js` becomes `ojs`. Native modes remain unchanged. Library version is independent
of source shape: `stdlib: "1"` selects `observable`, and `"2"` selects
`notebook-kit`. Missing declarations default to the source format's library.

Table cells call the classic library's `__query`, and chart cells call `Plot.auto`.
SQL cells of classic documents compile to `__query.sql`, which loads arrays, tables,
and files into a database. The `observable` profile takes `FileAttachment` and
`DuckDBClient` from the classic library, because its queries return row arrays.
HTML exports retain the runtime profile and the source origin, including declared
notebook resolutions.

The browser uses Notebook Kit's parsers and compiler for imported source too.
The widget requests dependency models over the private session's correlated
`observablejs:import` channel. Python caches source per session. The
runtime caches module definitions per resolved identity and resolution scope,
then uses native Runtime modules, imports, and derivation. Notebook Kit's public
`resolveImport` option maps notebook imports to the runtime's private module
protocol before compilation, so evaluation does not depend on the compiled
JavaScript export endpoint. Dependency modules
have separate libraries, attachment registries, and `db` and `vg` builtins, and
share the view's Runtime lifecycle. Runtime disposal owns all cell variables, including derived modules;
the source loader releases attachment registries after runtime invalidation.
Their cells remain lazy. Literal notebook imports require a source
resolver for standalone TypeScript mounts.

An `import … with` passes live variables of the notebook into the derived module,
which stays loaded while they change. The passed values may themselves use names from
that import. An update marks the cells that Observable Runtime will rerun as pending.
`affected.ts` reads them from the live variables, because the static graph can't tell
which imported names depend on a passed value.

Modern cells containing notebook imports lower the bindings into private input
variables before compilation, allowing calculations in the same cell to react
to imported values. Inspection retains the authored source and public bindings.

Notebook Kit's public `transpile`, `NotebookRuntime.define`, and `observe`
APIs own compilation, variable definitions, and output inspection. Observable
Runtime resolves asynchronous dependencies, supplies `invalidation`, advances
generators, and disposes their resources. The mount tracks selection, native
values, and host input ownership around those APIs.

The notebook source is the wire authority for its runtime profile and origin.
Python HTML serialization stores them in
`data-pyobservablejs-runtime-profile` and `data-pyobservablejs-origin`.
The widget forwards source without parallel profile or origin traits. The
runtime parses those attributes before analysis and adds scoped document
helpers, `width`, `dark`, attachments, and injected variables to the selected
library. Direct TypeScript callers using `NotebookSpec` choose the profile and
origin through mount options.

## Error propagation

The runtime's `diagnostics.ts` owns safe exception detail extraction and current
cell/runtime diagnostics. The widget publishes `_diagnostics` independently of
preview capture, with monotonic revision and the applied Python update sequence.
The Python `errors` namespace owns immutable diagnostic records and exception
formatting. `NotebookView.raise_for_errors()` raises the current report.

`NotebookView.ready()` uses the correlated request channel. The widget waits for
the requested Python sequence, awaits native `MountedNotebook.ready()`, and
replies with complete readback and diagnostics. Python accepts both through
the normal inbound state path before returning or raising. This checkpoint is
independent of ipywidgets trait throttling. Fatal diagnostics reject
pending operations. An accepted empty report clears previous failures.

## Headless execution

`@pyobservablejs/runtime/headless` exposes `evaluateNotebook`. It shares source
normalization, Notebook Kit compilation and definitions, dependency selection,
attachment scope, native value inventory, readiness, and diagnostics with browser
mounts. A non-rendering observer replaces Notebook Kit's display inspector. The
host supplies a DOM document. Displayed elements join it in notebook order, so cells
that query the page find them. Neither a mounted view nor anywidget participates.
`cell-evaluation.ts` owns named-value observers and cell diagnostic attribution
for both hosts; display and input observers remain in their respective hosts.

`@pyobservablejs/protocol` owns Python value encoding and read request validation.
The widget and `@pyobservablejs/engine-ts` import it. Dependencies point from either
adapter toward the protocol and runtime packages. The runtime never imports an
adapter or Python wire types.

### Embedded engine

Native wheels contain `observablejs._engine`, a [PyO3](https://pyo3.rs/)
extension built from `packages/engine-python`. It wraps the
`pyobservablejs-engine-rust` crate, which embeds [V8](https://v8.dev/) through
[deno_core](https://docs.rs/deno_core/) and has no Python dependency. Each
`Engine` owns one isolate on its own thread, spawned from a single V8 platform
thread. `deno_core` creates that platform, so its event loop runs the foreground
tasks that complete asynchronous WebAssembly compilation. The isolate loads the `deno_web` extension sources embedded at build
time, runs `src/bootstrap.js`, then evaluates the `@pyobservablejs/engine-ts`
bundle. See [the engine package](../packages/engine-ts/README.md) for module order
inside the bundle.

| Module                                | Owns                                                                      |
| ------------------------------------- | ------------------------------------------------------------------------- |
| `packages/engine-python/src/lib.rs`   | The Python `Engine` class, error mapping, and GIL release while waiting   |
| `packages/engine-rust/src/engine.rs`  | `Engine`, platform and isolate threads, message channels, and fork checks |
| `packages/engine-rust/src/control.rs` | Stopping one isolate and observing its end from other threads             |
| `packages/engine-rust/src/worker.rs`  | Web workers, each an isolate on its own thread that its owner stops       |
| `packages/engine-rust/src/isolate.rs` | `JsRuntime` construction, the heap limit, bootstrap, and the event loop   |
| `packages/engine-rust/src/host.rs`    | Host operations: send, receive, fetch, random bytes, and console capture  |
| `packages/engine-rust/src/loader.rs`  | Embedded bundle chunks and remote ES module loading                       |
| `packages/engine-rust/src/network.rs` | Network policy, `data:` URLs, and HTTP with policy-checked redirects      |
| `packages/engine-rust/src/cache.rs`   | Process and disk module caches with `Cache-Control` freshness             |

The integration tests in `packages/engine-rust/tests/engine.rs` drive real isolates
through the public `Engine` API.

Python sends JSON requests through an unbounded channel. JavaScript replies with
a JSON header and binary buffers, which Python receives as `bytes` without JSON
array conversion. `stop()` terminates running JavaScript and ends the event
loop, which bounds synchronous loops. The near-heap-limit callback terminates
execution and reports `MemoryError`, so heap exhaustion stops one isolate and
leaves the Python process running. Engines check their creator process ID and
refuse use after `fork`.

The network policy applies to the requested URL, every redirect target, and the
final URL of cached modules. Remote module source is cached per process and, with
a lifetime from `Cache-Control: max-age`, in the user cache directory that
`_host.module_cache_dir()` selects.

### Python hosts

Python `_controller.py` owns transport-independent definition and variable state.
`_widget_session.py` creates the anywidget transport on the first `view()` call
and mirrors coherent controller snapshots. `_view.py` owns the renderable widget
and its correlated read and state-publication boundaries. `_execution.py` owns a
private engine resource with one immutable snapshot. It applies current controller
bindings before preparing synchronous or asynchronous reads, including validation
of discovered dataset generations. Headless I/O never runs inside controller observers. Importing `observablejs` loads neither the native extension nor
Playwright.

`_host.py` owns request correlation, readiness, timeouts, and notebook source
callbacks for both engines, plus the embedded transport. `_analyzer.py` shares one
offline embedded engine for static analysis and closes it after 30 idle seconds.
Cancelling an awaited analysis lets it finish, since other notebooks share the engine.
Python metadata and state decoding are shared with browser views. Static inspection is
transferred at startup. Subsequent checkpoints carry monotonically revisioned
state, dataset metadata, and diagnostics.

`_chromium.py` runs the same command service in headless Chromium through
[Playwright for Python](https://playwright.dev/python/) on a private event loop
thread. The page calls `mountNotebook` directly, without a widget. A routed
virtual origin serves the packaged browser modules and receives framed responses.
The engine is explicit and fixed per execution. The protocol package also owns
shared cell readback encoding, while adapters own publication revisions and
delivery.

## Data namespaces

`_data.py` owns references. A `Selection` holds a target, path, columns, and row
range, and produces the wire request. `DataReference` reads it through an engine,
and `AsyncDataReference` through a view or an engine. `NotebookData`,
`AsyncNotebookData`, and `ViewData` create references by variable name or cell.
`_file_access.py` owns file references and `_conversions.py` owns optional
dataframe decoders. `_notebook_cells.py` owns cell handles, which read definitions
from the model and dependencies from the analysis. Every dataframe converter
returns the target library's native object.

A notebook keeps one `EvaluationPool` for each engine and network policy, so
`using(...)` with equal arguments returns the same evaluations. Reads reuse an
existing enclosing selection. Discovery keeps its exact catalog scope. Distinct
selections remain independent when no enclosing evaluation exists, preserving lazy
evaluation of unrelated cells. `_evaluation_pool.py` owns startup and cancellation
before handing an open evaluation to a caller.

The TypeScript protocol owns selection parsing, automatic Python-value read
representation, exact read encoding, and metadata-only descriptions. Runtime
value inventory settlement powers discovery independently of preview capture.
Exact reads validate and encode values in one traversal with an explicit budget.
Preview summarization is a separate contract and does not participate in full reads.
Anywidget requests and engine commands use these same contracts. Public namespace
methods hide wire records and transport revisions while retaining snapshot-safe
discovery references.
