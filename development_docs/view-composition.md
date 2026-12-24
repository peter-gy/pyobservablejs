# View composition

One Python `NotebookView` maps to one `mountNotebook` handle. The widget adapter
owns the model connection. The runtime owns the selected cells, DOM, input
controls, evaluation state, and disposal. The `Notebook` controller shares
definitions and controller values through its private session model.

## Component map

Paths are relative to their package's `src/` directory.

| Package and component                                   | Ownership                                                                        |
| ------------------------------------------------------- | -------------------------------------------------------------------------------- |
| `pyobservablejs/observablejs/_notebook.py`              | Owns the public notebook, its variables, and cell selection.                     |
| `pyobservablejs/observablejs/_notebook_cells.py`        | Owns canonical cell handles and their static analysis.                           |
| `pyobservablejs/observablejs/_view.py`                  | Owns the renderable widget, browser read requests, and detached view state.      |
| `pyobservablejs/observablejs/_observable_model.py`      | Adapts loaded classic or native Observable records to Notebook Kit HTML.         |
| `pyobservablejs/observablejs/_readback.py`              | Assembles changed cell results into detached Python state.                       |
| `widget/model.ts`                                       | Reads session references, selection traits, source, and mount options.           |
| `widget/view.ts`                                        | Resolves models, subscribes to changes, and forwards values to the mount.        |
| `protocol/values.ts`                                    | Encodes browser values and decodes Python wire values.                           |
| `widget/readback.ts`                                    | Publishes complete wire snapshots with monotonic transport revisions.            |
| `widget/imports.ts`                                     | Correlates dependency source requests over the anywidget custom-message channel. |
| `runtime/mount.ts`                                      | Owns notebook preparation, render attempts, variable methods, and disposal.      |
| `runtime/source.ts`                                     | Parses Notebook Kit source profile, identity, and dependency resolutions.        |
| `runtime/notebook-imports.ts`                           | Lowers notebook imports before Notebook Kit compiles modern cells.               |
| `runtime/modules.ts` and `runtime/module-definition.ts` | Resolve source and define lazy native Runtime modules.                           |
| `runtime/composition.ts`                                | Expands dependencies and maps selected and hidden cell targets.                  |
| `runtime/cell-evaluation.ts`                            | Observes native named values and owns shared cell diagnostic attribution.        |
| `runtime/cell-renderer.ts`                              | Defines browser cells and wraps display observers with DOM and input behavior.   |
| `runtime/inputs.ts` and `runtime/view-inputs.ts`        | Apply injected variables and coordinate named controls and interaction events.   |
| `runtime/cell-state.ts` and `runtime/state.ts`          | Aggregate observer channels into native cell results and evaluation snapshots.   |
| `runtime/dom.ts` and `runtime/highlight.ts`             | Render cell containers, errors, and highlighted source.                          |
| `runtime/themes.ts` and `runtime/styles/`               | Install scoped notebook styles and match the page around the notebook.           |

## Model boundary

`_NotebookSession` carries the definition, attachments, theme, Python
variables, named browser inputs, render options, and cell keys. Source-backed
definitions carry their runtime profile and origin inside the Notebook Kit HTML.
`NotebookView` carries an anywidget session reference, normalized cell indexes,
the `_capture_state` boolean, and its readback fields.

Each variable is a session model field of its own, named `_variable:<name>`, so a
change sends that value alone. `_variable_names` lists the current names. A later message
sets `_variable_update` to the sequence, kind, and names of the change, because
hosts can announce the fields of one message in any order. Data frames travel by
column and become rows in the browser.

The widget resolves `_session` with `host.getModel` and requires
`_model_role="session"`. The wire reference is `anywidget:<model_id>`, using
[anywidget's model-reference protocol](https://anywidget.dev/en/afm/).
Session data travels through the session model's synchronization channel.

Views of one frontend build share one evaluated module graph per page, across
notebooks and kernels. The graph outlives the view that loaded it. Hold
module-level state in `runtime` and `widget` in weak collections keyed by
runtime or element, so that mounts stay independent. anywidget passes a new
model object to `initialize` and to each `render`, so a model cannot be the key.

```mermaid
flowchart TB
  notebook["Python Notebook"] --> session["Private session model"]
  notebook --> viewA["NotebookView A"]
  notebook --> viewB["NotebookView B"]
  session --> viewA
  session --> viewB
  viewA --> mountA["Mount A"] --> stateA["Python ViewState A"]
  viewB --> mountB["Mount B"] --> stateB["Python ViewState B"]
```

## Selection and dependencies

Python resolves each public selector to a canonical cell handle, rejects
duplicates, and sorts selected indexes into notebook order. `_cell_indexes`
carries `None` for the full notebook or a nonempty list for a selection. The
widget validates the trait and forwards it as the mount's `selection` option.

The runtime validates indexes against the parsed notebook and computes each
selected cell's transitive dependencies. `selectedIndexes` controls visible
output and result capture. `renderIndexes` includes the selected cells and
hidden dependencies. Python `view.graph` derives the same closure from the static
analysis.

Cells are defined in notebook order. Dependency wrappers receive `hidden` and
`aria-hidden="true"`. Their observers omit Notebook Kit's visibility node so
the hidden dependency can evaluate while a selected cell waits for its value.

## Mount lifecycle

1. The widget resolves the referenced session and subscribes to model changes.
2. It decodes variables and shared inputs, then passes the source and options
   to `mountNotebook`.
3. The runtime normalizes the source, analyzes its graph, and resolves selection.
4. The mount creates its DOM root, installs styles in the document or shadow
   root, and opens a scoped runtime with attachments and injected variables.
5. Selected results become pending, then the runtime defines every included cell.
6. Named controls register interaction listeners, restore input state, and
   receive initial injected values.
7. Runtime observers publish native results. The widget serializes snapshots
   and sends them to Python.

Changes to selection, source, spec, attachments, render options, or cell keys
replace the mount. A theme change calls `setTheme`. Python `set` patches call
`updateVariables`. Replacement calls `replaceVariables`, rebuilding evaluation
with the new injected environment while retaining the mount's prepared source,
selection, and read-only graph in pending and settled snapshots.

## Variables and named inputs

Injected variables take ownership of matching authored names. A patch updates
the live runtime. Replacement releases omitted names to authored evaluation.
Named `viewof` controls receive representable values through their native
properties. A value that the control cannot represent becomes an injected
runtime definition. A later representable value reconnects the control's input
dependency.

The runtime emits `onInput(name, value)` for browser interactions. The widget
encodes the value and publishes supported shared inputs to `_view_values`.
Sibling adapters decode the mapping and call `setInputs`. Programmatic writes
recompute dependent cells while suppressing another interaction callback.

A control can coerce a property write before round-trip validation suppresses
its input events. The widget codec determines which values can be shared across
Python views. Native TypeScript mounts retain native control values.

When Python takes ownership of a name, the adapter clears the session's shared
input before forwarding the variable update. Sequence numbers reject repeated
or delayed `_variable_update` patches.

## Evaluation state and wire publication

The runtime's `EvaluationState` owns render attempts, input revisions, pending
results, and observer channel generations. The settled revision advances after
every pending selected result terminates. Listeners hear about settlement in a
microtask, while a snapshot reports it as soon as no result is pending. A disjoint input change preserves
already-running work. A new attempt or superseding change rejects stale tokens.

Native snapshots expose `inputRevision`, `settledRevision`, `pending`, `graph`,
`results`, and `errors`. Snapshot records and graph collections are read-only.
Hosts that only request state materialize a snapshot on access. Readiness checks
use revision and pending counters without copying cell results. An `onState`
subscriber still receives each snapshot synchronously. Unchanged cell records
are shared across snapshots. Captured values keep their
native identities and remain owned by their caller.

`ReadbackPublisher` writes each cell result to a model field of its own,
`_result_<index>`, and only when that result changed. `_readback` carries
`revision`, `input_revision`, `settled_revision`, `pending`, `errors`, and
`results`, which maps each selected cell to the version of its result. A version is
the readback revision that first included the result. The publisher serializes
values, records serialization errors, and keeps revisions monotonic across mount
replacements. The `_inspection` trait carries the graph.

Capture runs synchronously so later mutations cannot alter a queued wire value. The
publisher reuses empty cell encodings. Cached encodings that consume budget still
require the same available capacity, so preceding cells can change whether later
values are summarized. It publishes at most once every 50 ms and holds a pending
state for that long, because evaluation usually settles first. Hosts forward each
publication to the kernel, and marimo reruns the cells that use the view. Its
generation guard rejects publication from a replaced mount.

Python `BrowserReadback` decodes each arriving result once. `NotebookView.set_state`
replaces `NotebookView.state` when Python holds every result that `_readback` names.
An invalid message leaves the accepted results and revision unchanged.

Every browser tab that shows a view writes the same model, so each publisher marks
its fields with a random `publisher` identity, and the tab that published last wins.
When Python lacks a named result, after it rejected a message or accepted another
tab, it sends a `resend` message and that publisher writes every result again.

Results stay out of the Python traits, so displaying a view again does not send
them back to the browser.

`_capture_state=False` passes `captureState: false` to the mount and skips wire
publication. Rendering, variables, and named inputs continue independently of
state capture.

## Teardown

The widget aborts its model subscriptions and disposes the mount. Runtime
disposal aborts input and cell listeners, disposes Observable evaluation,
unregisters attachments, revokes owned object URLs, and clears its element.
Late callbacks cannot publish after the abort boundary. Styles installed for
the owning document or shadow root remain available to sibling mounts.

Python `NotebookView.close()` closes one display model. `Notebook.close()`
closes every tracked view and then its private session.
