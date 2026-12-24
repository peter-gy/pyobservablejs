import anywidgetBundle from "anywidget-bundle";
import { defineConfig } from "vite-plus";

export default defineConfig({
	build: {
		// Vite keeps the whitespace of ES libraries. Each page loads this bundle through the kernel.
		rolldownOptions: { output: { minify: true } },
	},
	plugins: [
		anywidgetBundle({
			app: "@pyobservablejs/widget",
			outDir: "src/observablejs/static",
		}),
	],
});
