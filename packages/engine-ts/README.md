# Notebook engine

`@pyobservablejs/engine-ts` builds the headless notebook service for two hosts:

| Output                             | Host                                                      | Python owner                        |
| ---------------------------------- | --------------------------------------------------------- | ----------------------------------- |
| `packages/engine-rust/bundle/*.js` | V8 isolate in the `pyobservablejs-engine-rust` Rust crate | `observablejs._host.EmbeddedEngine` |
| `dist/browser/*.js`                | Headless Chromium page driven by Playwright               | `observablejs._chromium`            |

Both hosts run `createService` from `service.ts`. It owns commands, notebook
source requests, snapshots, and diagnostics. The package imports runtime
execution and the shared Python codecs from `@pyobservablejs/protocol`. It has
no dependency on anywidget or the widget adapter.

## Embedded entry

`embedded.ts` is the V8 bundle entry. Rust evaluates `bootstrap.js` first, which
installs the web platform globals from `deno_web` and the host operations. Module
order inside the bundle then fixes the remaining setup:

1. `prelude.ts` claims the host operations and installs `fetch`, `Headers`,
   `Request`, `Response`, WebAssembly's streaming functions, and Node's immediate
   timers.
2. `dom.ts` creates a Happy DOM `GlobalWindow` before Notebook Kit loads, since
   Notebook Kit reads `document` at import time. It copies the window onto the
   isolate's global object, so `window === globalThis`. Host globals keep precedence,
   except for the event classes that DOM elements dispatch.
3. `embedded.ts` sends `{type: "ready"}` and dispatches each JSON request in
   arrival order until Python closes the engine.

| Module            | Owns                                                                           |
| ----------------- | ------------------------------------------------------------------------------ |
| `window.ts`       | Browser behavior that Happy DOM leaves out, such as valid `range` input values |
| `markup.ts`       | HTML parsing with parse5, by the HTML standard                                 |
| `selectors.ts`    | CSS selectors with css-select, by the CSS standard                             |
| `resources.ts`    | Script execution, stylesheet `load` events, and requests of images and XHR     |
| `canvas.ts`       | The 2D context: drawing state, estimated text widths, and recorded rectangles  |
| `pixels.ts`       | Exact pixels of rectangles and image data, and PNG encoding                    |
| `observers.ts`    | Intersection and resize observers for a visible page 640 pixels wide           |
| `worker.ts`       | The `Worker` class over the host's worker isolates                             |
| `worker-scope.ts` | The global scope of a worker, built as the separate `worker.js` entry          |

`definition.ts` answers requests about notebook sources, which need no evaluation. The
embedded service uses it, and `vite.definition.config.ts` builds it as one script that
Pyodide runs in its host's JavaScript engine, with [linkedom](https://github.com/WebReflection/linkedom)
as the DOM.

The page has no layout and draws nothing. Reading a canvas that holds anything but
rectangles and image data raises an error that names Chromium. `getContext("webgl")`
returns `null`, as on a device without a GPU. Scripts run in the isolate's global
scope, so `d3-require` loads the libraries of classic notebooks as it does on a page.

Responses cross the host boundary as a JSON header string plus `Uint8Array`
buffers. Request IDs correlate concurrent reads. Notebook source requests travel
in the opposite direction over the same channel.

Happy DOM imports Node built-ins. `vite.config.ts` aliases each one to a shim in
`src/node/` backed by web APIs, and bundles `Buffer` where Happy DOM reads the
global. Paths that need Node I/O raise when called. Vite keeps lazy chunks separate,
and Rust embeds every chunk and serves it from `pyobservablejs:/<file>.js`.

`fetch.ts` implements `fetch` over the host's network operation. Rust applies
the notebook network policy, follows redirects, and returns complete bodies.
`blob:` URLs resolve in the page and its workers, with byte ranges. `wasm.ts`
implements `WebAssembly.compileStreaming` and `WebAssembly.instantiateStreaming` over
those complete bodies. V8's own versions abort the process when the embedder streams
no responses.

## Chromium entry

`browser.ts` mounts notebooks with `mountNotebook` in a real page. Python serves
the page and its modules from a routed virtual origin and receives each response
as one frame posted to `/response`. `encodeFrame` from the protocol package
writes that frame.

## Build

```sh
pixi run pnpm --filter @pyobservablejs/engine-ts build
```

The V8 bundle goes to `packages/engine-rust/bundle/`, where the Rust
engine crate embeds it. The Chromium page goes to `dist/browser/`, and the
Python package build copies it into `observablejs/static/chromium/`.
