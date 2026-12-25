// Python loads these engine builds itself, so they stay out of the widget manifest.
import { cp, rm } from "node:fs/promises";

const engine = new URL("./dist/", import.meta.resolve("@pyobservablejs/engine-ts/package.json"));
const target = new URL("../src/observablejs/static/", import.meta.url);

// The Chromium page.
await rm(new URL("chromium/", target), { recursive: true, force: true });
await cp(new URL("browser/", engine), new URL("chromium/", target), { recursive: true });

// The library that reads notebook sources in Pyodide.
await cp(new URL("definition/definition.js", engine), new URL("definition.js", target));
