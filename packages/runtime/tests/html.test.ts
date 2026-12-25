import { deserialize } from "@observablehq/notebook-kit";
import { expect, test } from "vite-plus/test";
import { writeNotebookHtml } from "../src/html";
import { normalizeNotebook } from "../src/source";

test("writes HTML that Notebook Kit and this package read back", () => {
	const source = normalizeNotebook(
		{
			title: "Sales & <costs>",
			theme: { light: "air", dark: "ink" },
			cells: [
				{ id: 7, key: "intro", mode: "md", value: "# Title\n\n  indented", pinned: false },
				{ id: 2, key: null, mode: "html", value: "<script>1</script>\r\n<b>2</b>", hidden: true, output: "panel" },
				{ id: 3, mode: "sql", value: 'SELECT "a"', database: 'var:"db"', since: new Date("2026-01-02") },
				{ id: 4, mode: "node", value: "process.stdout.write('1')", format: "json" },
				{ id: 5, mode: "ojs", value: "html`<script></script" },
			],
		},
		{ runtimeProfile: "observable", origin: { id: "0123456789abcdef", format: "classic", resolutions: {} } },
	);
	const html = writeNotebookHtml(source);
	const restored = normalizeNotebook(html);
	const cells = source.notebook.cells.map((cell) => ({ ...cell, value: cell.value.replaceAll("\r\n", "\n") }));
	expect(restored).toEqual({ ...source, notebook: { ...source.notebook, cells } });
	expect(deserialize(html).cells.map(({ id, mode, value }) => ({ id, mode, value }))).toEqual(
		cells.map(({ id, mode, value }) => ({ id, mode, value })),
	);
});

test("names a theme only for a notebook that has one", () => {
	expect(normalizeNotebook("<notebook></notebook>").theme).toBeNull();
	expect(normalizeNotebook('<notebook theme="slate"></notebook>').theme).toBe("slate");
	expect(writeNotebookHtml(normalizeNotebook({ cells: [] }))).not.toContain("theme");
});

test("rejects sources that define no notebook or repeat an identity", () => {
	expect(() => normalizeNotebook("<p>text</p>")).toThrow("no <notebook> element");
	expect(() => normalizeNotebook('<notebook data-pyobservablejs-runtime-profile="x"></notebook>')).toThrow("Unknown");
	expect(() =>
		normalizeNotebook({
			cells: [
				{ id: 1, key: "a", value: "" },
				{ id: 2, key: "a", value: "" },
			],
		}),
	).toThrow("keys must be unique: a");
	expect(() =>
		normalizeNotebook({
			cells: [
				{ id: 1, value: "" },
				{ id: 1, value: "" },
			],
		}),
	).toThrow("ids must be unique");
});
