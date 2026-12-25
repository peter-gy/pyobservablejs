import { fileURLToPath } from "node:url";
import { defineConfig } from "vite-plus";

// The runtime reads HTML with the DOMParser of its host.
const linkedom = fileURLToPath(import.meta.resolve("linkedom"));

// Pyodide evaluates this script in its own JavaScript engine, which may be a
// worker without a DOM.
export default defineConfig({
	build: {
		target: "esnext",
		outDir: "dist/definition",
		lib: {
			entry: "src/definition.ts",
			name: "observablejs",
			formats: ["iife"],
			fileName: () => "definition.js",
		},
		minify: true,
		rolldownOptions: {
			transform: { inject: { DOMParser: [linkedom, "DOMParser"] } },
			output: { minify: true },
		},
	},
});
