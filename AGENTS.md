# pyobservablejs

`pyobservablejs` is a browser-first Python interface to Observable Notebook Kit.
Python owns notebook construction, serialization, attachments, and controller
state. TypeScript owns analysis and evaluation in browsers, headless Chromium,
and the V8 isolate embedded in native wheels.
Browser TypeScript owns rendering, browser input
synchronization, and view readback. Keep the public controller, private session
transport, and renderable view separate.

## Architecture

- `Notebook` is the public traitlets controller. It owns the prepared notebook
  definition, canonical cell handles, Python variables, attachment records,
  theme, lifecycle, and a detached `NotebookState` snapshot. `cells` and `graph`
  expose static analysis, `data` and `files` create references that convert to
  Python values, and `variables` is a mutable mapping. `render_html` and
  `render_png` evaluate headlessly. `with_variables` creates an independent
  binding. Engines and evaluations stay private.
- `_NotebookSession` is the lazily created private anywidget model. It carries the definition,
  attachments, theme, options, Python variables, shared browser inputs, and cell
  keys to each view. Source HTML carries its runtime profile and origin. Browser
  results stay on the view model.
- `NotebookView` is the public renderable anywidget. Each call to
  `Notebook.view()` creates one view model, DOM lifecycle, Notebook Kit runtime,
  and detached `ViewState`. Views from one notebook share session inputs while
  keeping evaluation and readback independent. Displaying a `Notebook` creates a
  view for that output.
- `packages/runtime/` owns the standalone `mountNotebook` TypeScript API,
  Notebook Kit source normalization, analysis, dependency selection, execution,
  attachments, native variables, input controls, DOM, styles, evaluation state,
  and disposal. Keep its dependencies independent of Python and anywidget.
- `packages/protocol/` owns Python wire codecs and exact read contracts shared by adapters.
- `packages/engine-ts/` owns the headless command service and its two entries: the
  embedded V8 bundle with Happy DOM, Node built-in shims, and `fetch` over host
  operations, and the Chromium page. It also builds the definition library, which
  reads sources in Pyodide. It imports runtime and protocol, never widget or anywidget.
- `packages/engine-rust/` owns the Rust `Engine`: V8 platform and isolate
  threads, web workers, host operations, module loading, network policy, the
  module cache, heap limits, and teardown. It has no Python dependency.
- `packages/engine-python/` owns the private PyO3 extension
  `observablejs._engine` over that crate. `_host.py` and `_chromium.py` own the
  Python side of each engine.
- `packages/widget/` owns anywidget model resolution and subscriptions, variable patch ordering, shared-input transport, and revisioned
  readback publication. It calls the runtime mount API through `workspace:*`.
- `packages/pyobservablejs/` owns the public Python API,
  `observablejs.types` input mappings and state types, private traitlets models,
  final browser bundle, native and pure wheels, and sdist.
- The npm `anywidget-bundle` package owns the Vite plugin, browser module
  transport, manifest, and lifecycle protocol. The Python `anywidget-bundle`
  distribution owns the matching manifest and custom-message response APIs.
- `apps/docs/` owns the Docusaurus site and mdx-marimo integration.
  `development_docs/` owns contributor architecture, workspace, build, and
  runtime composition documentation.
- A release-bearing pull request owns the package version. `scripts/release.sh`
  tags a clean, synchronized `main` commit after CI passes. The Publish package
  workflow owns artifact validation, Trusted Publishing, public PyPI
  verification, and release notes.

Read [Architecture](development_docs/architecture.md) before changing runtime
ownership. Read [View composition](development_docs/view-composition.md) before
changing selection, synchronization, readback, or teardown. Use
[Workspace](development_docs/workspace.md) for the package graph and artifact
contracts and [Development](development_docs/development.md) for commands and
browser checks.

## Core invariants

- `NotebookCell.key` is public cell identity. `id` is Notebook Kit
  serialization metadata. `index` records notebook order. Public selection is
  key-based and accepts key strings, keyed authored `Cell` objects, or canonical
  handles from the same notebook.
- The `Notebook.state` and `NotebookView.state` traits publish detached,
  read-only snapshots and notify traitlets observers. Keep them as the public
  state access paths. Controller writes go through the `variables` mapping or
  theme assignment. One `update()` call is one patch.
- `_readback` names one complete state with `revision`, `input_revision`,
  `settled_revision`, `pending`, `results`, and `errors`. `results` holds the
  version of each cell's own `_result_<index>` field, which travels only when the
  cell changes. Browser transport revisions increase monotonically. Attempt
  tokens, input revisions, and observer generations reject stale callbacks.
  Python validates the full shape, replaces `NotebookView.state` once it holds
  every named result, and asks the publishing tab to resend when it lacks one. A
  view created with `capture_state=False` renders
  with its initial `ViewState` and skips browser readback publication.
- Runtime evaluation state contains native values and camelCase fields.
  Snapshot records and graph collections are read-only, while captured native
  identities remain caller-owned. Preserve the prepared source and graph during
  variable replacement. Keep Python value tags and snake_case wire mapping in the protocol package.
  Each adapter owns its transport revisions.
- TypeScript owns notebook sources: reading HTML, specifications, and ObservableHQ
  documents, writing HTML, static analysis, and dataset recognition. Python passes a
  source through unchanged, decodes one `NotebookInspection` in `_inspection.py`, and
  exposes it through `NotebookCell` and `NotebookGraph`. Add source rules to
  `packages/runtime`, never to Python.
- The `_generation` trait names the evaluation that answers a view's requests, and
  `_datasets` carries its live catalog behind the read-only `NotebookView.datasets`
  trait. Both are independent of preview capture. Full reads use correlated custom
  messages and Arrow IPC buffers. Keep the request client separate from decoding.
- Each Python-owned value has its own `_variable:<name>` session field, and
  `_variable_update` names the changed ones in a later message. `_view_values`
  carries serializable named browser inputs across views. When Python takes
  ownership of a name, clear its browser value before applying the Python value.
  Variable patches update the live runtime. Variable replacement rebuilds the
  runtime so released names return to Notebook Kit evaluation.
- `NotebookModel.source` is Notebook Kit HTML, a specification, or an ObservableHQ
  document, and reaches engines and views as `_source`. HTML and documents own their
  theme, runtime profile, source identity, and dependency resolutions.
  Preserve these across import and serialization. Send `pinned` as an explicit
  boolean for authored cells because Notebook Kit treats an omitted value as pinned.
- TypeScript owns notebook import compilation, resolution, native Runtime module
  definition, library and attachment scope, caching, and disposal. Python
  `NotebookImports` answers every request for an imported source, from `NotebookModel.imports` or the
  ObservableHQ document API, for widget sessions and engines alike.
- `packages/runtime/src/styles/` owns notebook CSS. Runtime `themes.ts` combines
  it with the Notebook Kit and Inputs stylesheets and installs the result in the
  owning document or shadow root. `base.css` restores the browser defaults that
  hosts reset. Keep element rules at the weight of a bare element, so the styles
  of a cell override them. Scope component rules to pyobservablejs root classes so
  standalone and widget mounts share the same rendering path. A notebook without a
  theme follows its host's font, colors, and color scheme.
- Each headless execution owns one engine. A timeout or cancelled asynchronous
  read closes it, which bounds synchronous JavaScript. The embedded engine stops
  one isolate on heap exhaustion and refuses use after `fork`. Both engines apply
  the notebook network policy to fetches and imports. The embedded engine also
  checks every redirect target and cached module. Static inspection shares one
  offline embedded engine.

## Diagnostics

Runtime `diagnostics.ts` owns structured errors. Widget `_diagnostics` publishes
`revision`, applied Python `sequence`, and current errors independently of
preview capture. Python `observablejs.errors` owns custom exceptions and immutable
diagnostic records. Preserve browser stacks, causes, source excerpts, and actual
component ownership. Keep authored failures distinct from infrastructure faults.

`NotebookView.ready()` is a correlated sequence-aware checkpoint. The browser
applies the requested Python update and replies with readback and diagnostics
snapshots, independently of trait throttling.
`raise_for_errors()` checks the latest received report. Accepted empty reports
clear failures. Fatal diagnostics and protocol failures reject pending requests.

## Dependency rule

Cross-package TypeScript imports use package names. The widget may import the
runtime. The runtime must stay independent of the widget, anywidget, and Python
packaging. The private `@pyobservablejs/python` workspace package composes the
widget with npm `anywidget-bundle`. The PyPI `anywidget-bundle` requirement is a
floor at the release matching the npm package. Raise both together.

The runtime root exports mounting, inspection, dataset utilities, and contract
types. Its built `/inspect` entry supports Node source analysis, `/headless` exposes
non-rendering evaluation, `/diagnostics` exposes DOM-independent error contracts, and `/values`
exposes native value utilities for adapters. Keep internal execution, observer,
and rendering modules behind these package entry points.

Python and TypeScript communicate through the private session model and each
view's traits. Change both sides when a trait, serialized value, manifest, or
message shape crosses that boundary. Keep private session transport off the
public `Notebook` API.

## Tooling and generated files

[Pixi](https://pixi.prefix.dev/) owns system tools: Node, pnpm, uv, Rust,
Python interpreters, `cargo-deny`, `cargo-shear`, and `actionlint`, locked in
`pixi.lock`. `pixi.toml` defines every repository task. Language package
managers own their graphs in `pnpm-lock.yaml`, `uv.lock`, and `Cargo.lock`.
Every resolver accepts releases at least two days old, except for
`anywidget-bundle`, which this repository's maintainer publishes.

The root `package.json` and `vite.config.ts` own JavaScript orchestration and
shared Vite+ policy. Lint rules extend
[`@cloudflare/oxlint-config`](https://github.com/cloudflare/oxlint-config). Package manifests own dependencies, tests, and builds. Use
the pnpm catalog for shared external versions.

The root `pyproject.toml` is a virtual uv workspace. The publishable project,
Maturin configuration for native wheels, and Hatch configuration for the pure
wheel live in `packages/pyobservablejs/pyproject.toml`. Scope package builds and
metadata commands with `--package pyobservablejs`. Use
`--all-packages --extra chromium` for shared Python checks so the root
development group and the package Chromium extra are both installed.

The root `Cargo.toml` is a virtual Cargo workspace. It owns shared dependency
versions, lints, and the release profile. `rustfmt.toml`, `clippy.toml`, and
`deny.toml` own Rust formatting, Clippy test allowances, and dependency policy.
`packages/pyobservablejs/native_build.py` verifies the V8 archives pinned in
`native-archives.json` for every Cargo and Maturin build.

Runtime Python requirements are plain lower bounds that `pixi run test-floors`
tests.

Prefer dependency-provided types. The parser and classic standard-library
packages do not publish types, so their declarations stay with the runtime
consumer in `packages/runtime/src/types/`.

These paths are generated:

- `packages/*/dist/`
- `packages/pyobservablejs/src/observablejs/static/`
- `packages/engine-rust/bundle/`
- `target/`
- `dist/`
- `apps/docs/.docusaurus/`
- `apps/docs/build/`

Change source and rebuild. Do not hand-edit generated output.

## Mandatory handoff gate

Run the complete local gate before handing off a repository change:

```sh
pixi run check
```

Vite+ owns JavaScript formatting, linting, type checks, tests, and package
builds. uv owns Python formatting, linting, type checks, tests, and packaging.
Cargo owns Rust formatting, Clippy, tests, and dependency audits.
Fix underlying failures. Do not suppress checks. Inspect the final diff for
unrelated edits, stale generated files, listener cleanup, cross-language drift,
and package-boundary violations.

## Verification by boundary

- Test Python behavior through the public `observablejs` API. Test private
  session and view traits when the cross-language wire contract is the subject.
- Test TypeScript behavior through runtime, widget, Vite, DOM, and generated
  artifact contracts. Wait on observable state, not elapsed time.
- Validate Docusaurus MDX source with `pixi run docs`. Serve the generated site
  with `pixi run docs-serve` when browser inspection is required. The GitHub Pages
  workflow owns pull-request docs validation and `main` deployment.
- Validate frontend, notebook, and docs behavior with `$agent-browser`. Exercise
  JupyterLab, mdx-marimo pages, and Python variable synchronization as relevant.
  Check console and page errors, then stop every browser session and local
  server.
- Build the native wheel from the produced sdist when packaging changes. The
  sdist carries browser assets and the engine bundle and must build outside the
  TypeScript workspace. Check the pure wheel with `pixi run test-pyodide`.

Published docs explain notebook authoring, frontend use, synchronized values,
and source imports. Keep package layout, release mechanics, generated artifacts,
and contributor workflows in `development_docs/`.

Comments should explain lifecycle ordering, invariants, cache behavior,
cross-runtime parity, generated-artifact constraints, or bailout reasons.
Delete comments that restate the code.
