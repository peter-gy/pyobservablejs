// The pure wheel serves anywidget hosts that run Python in Pyodide, such as
// marimo WebAssembly notebooks and JupyterLite.
import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { test } from "node:test";
import { loadPyodide } from "pyodide";

const dist = new URL("../../../dist/pure/", import.meta.url);

await test("the pure wheel builds notebooks and views in Pyodide", { timeout: 300_000 }, async () => {
	const wheel = readdirSync(dist).find((name) => name.endsWith("-py3-none-any.whl"));
	assert.ok(wheel, "Run pixi run build-pure to produce dist/pure");
	const pyodide = await loadPyodide();
	await pyodide.loadPackage("micropip");
	// oxlint-disable-next-line typescript/no-unsafe-call -- Pyodide types its file system and results as any.
	pyodide.FS.writeFile(`/tmp/${wheel}`, readFileSync(new URL(wheel, dist)));
	const result = await pyodide.runPythonAsync(`
import micropip
await micropip.install("emfs:/tmp/${wheel}")
import observablejs as obs

notebook = obs.Notebook(obs.ojs("answer = 6 * 7", key="answer"), obs.ojs("answer + 1"))
view = notebook.view("answer")
try:
    notebook.data["answer"].to_python()
    headless = "evaluated"
except ImportError as error:
    headless = str(error)
document = {
    "nodes": [{"id": 1, "mode": "js", "value": "x = y"}, {"id": 2, "mode": "js", "value": "y = 2"}],
}
imported = obs.Notebook.from_observablehq_document(document)
restored = obs.Notebook.from_html(imported.to_html())
[
    type(view).__name__,
    view.notebook.cells["answer"].key,
    headless,
    [edge.variable for edge in notebook.graph.edges],
    [[cell.key, list(cell.defines)] for cell in restored.cells],
]
`);
	// oxlint-disable-next-line typescript/no-unsafe-call
	assert.deepEqual(result.toJs(), [
		"NotebookView",
		"answer",
		"The embedded engine needs a native pyobservablejs wheel, and this platform has none. " +
			"Cells written in Python still display in views.",
		["answer"],
		[
			["cell-1", ["x"]],
			["cell-2", ["y"]],
		],
	]);
});
