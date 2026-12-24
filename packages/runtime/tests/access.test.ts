import { library } from "@observablehq/notebook-kit/runtime";
import { afterEach, expect, test, vi } from "vite-plus/test";
import { inspectNotebook, mountNotebook } from "../src";
import type { NotebookSpec } from "../src";
import { evaluateNotebook } from "../src/evaluate";

const mounts: Array<{ dispose(): void }> = [];
afterEach(() => {
	for (const mount of mounts.splice(0)) {
		mount.dispose();
	}
	vi.restoreAllMocks();
});

test("indexes declared and referenced attachments in source order", () => {
	const info = inspectNotebook(
		{
			cells: [
				{ id: 1, mode: "js", value: 'const files = [FileAttachment("z.csv"), FileAttachment("z.csv")];' },
				{ id: 2, mode: "js", value: 'const a = FileAttachment("a.csv");' },
				{ id: 3, mode: "js", value: 'const z = FileAttachment("z.csv");' },
			],
		},
		{ attachments: { "unused.csv": { url: "https://example.test/unused.csv" } } },
	);
	expect(info.attachments.map(({ name, cells }) => ({ name, cells }))).toEqual([
		{ name: "unused.csv", cells: [] },
		{ name: "z.csv", cells: [0, 2] },
		{ name: "a.csv", cells: [1] },
	]);
});

test.each(["mounted", "headless"])("reads everything a cell displays from a %s notebook", async (host) => {
	vi.spyOn(library, "html").mockResolvedValue((strings: TemplateStringsArray, ...values: Array<string>) => {
		const template = document.createElement("div");
		template.innerHTML = String.raw(strings, ...values);
		const element = template.firstElementChild;
		element?.remove();
		return element;
	});
	const source: NotebookSpec = {
		cells: [
			{ id: 1, mode: "js", value: 'const label = "b"; display(html`<b>${label}</b>`); display(html`<i>i</i>`);' },
			{ id: 2, mode: "ojs", value: "answer = 42" },
			{ id: 3, mode: "ojs", value: "quiet = 1", hidden: true },
		],
	};
	const notebook = host === "mounted" ? mountNotebook(document.createElement("div"), source) : evaluateNotebook(source);
	mounts.push(notebook);
	const [program, expression, hidden] = await Promise.all(
		[0, 1, 2].map(async (cell) => (await notebook.read({ cell }, { format: "html" })).data),
	);
	expect(program).toBe("<b>b</b><i>i</i>");
	expect(expression).toContain("42");
	expect(hidden).toBe("");
	await expect(notebook.read("answer", { format: "html" })).rejects.toThrow("HTML reads select a cell");
});

test("reads an attachment through an equivalent path", async () => {
	const mount = mountNotebook(
		document.createElement("div"),
		{ cells: [] },
		{ attachments: { "./rows.csv": { url: "data:text/csv,x" } } },
	);
	mounts.push(mount);
	const read = await mount.read({ attachment: "data/../rows.csv" });
	expect(read).toMatchObject({ name: "rows.csv", data: new Uint8Array([120]) });
});

test("identifies attachments by their path relative to the notebook", () => {
	const url = "https://example.test/remote.csv";
	const info = inspectNotebook(
		{
			cells: [
				{ id: 1, mode: "js", value: 'const rows = FileAttachment("./data/../rows.csv");' },
				{ id: 2, mode: "ojs", value: 'again = FileAttachment("./rows.csv")' },
				{ id: 3, mode: "tsx", value: "const el = <img src={FileAttachment(`logo.png`).href} />;" },
				{ id: 4, mode: "sql", value: "SELECT 1", database: "file:./chinook.db" },
				{ id: 5, mode: "js", value: `const remote = FileAttachment("${url}");` },
			],
		},
		{ attachments: { "./rows.csv": { url: "data:text/csv,x" } } },
	);
	expect(info.attachments).toEqual([
		{ name: "rows.csv", url: "data:text/csv,x", cells: [0, 1] },
		{ name: "logo.png", url: null, cells: [2] },
		{ name: "chinook.db", url: null, cells: [3] },
		{ name: url, url, cells: [4] },
	]);
});

test("inspects React cells with typed props, components, and imports inside JSX", () => {
	const info = inspectNotebook({
		cells: [
			{
				id: 1,
				mode: "tsx",
				value: `import {format} from "npm:d3-format@3";
function Row({name, load}: {name: string; load?: () => Promise<unknown>}) {
	return <li onClick={load}>{name}: {format(".1f")(total)}</li>;
}`,
			},
			{
				id: 2,
				mode: "tsx",
				value: '<ul><Row name="a" load={() => import("npm:d3-array@3")} />{fetch("/rows").name}</ul>',
			},
		],
	});
	expect(info.cells.map((cell) => cell.error)).toEqual([undefined, undefined]);
	expect(info.cells.map((cell) => new Set(cell.references))).toEqual([
		new Set(["JSX", "total"]),
		new Set(["JSX", "Row"]),
	]);
	expect(info.cells[1]?.urls).toEqual(["/rows"]);
	expect(info.graph.edges).toEqual([{ from: 1, to: 2, variable: "Row" }]);
	expect(info.imports.map(({ cell, kind, resolved }) => ({ cell, kind, resolved }))).toEqual([
		{ cell: 0, kind: "static", resolved: "https://esm.sh/d3-format@3" },
		{ cell: 1, kind: "dynamic", resolved: "https://esm.sh/d3-array@3" },
	]);
});

test("inspects imports in SQL database metadata", () => {
	const info = inspectNotebook({
		cells: [{ id: 1, mode: "sql", value: "SELECT 1", database: 'var:(await import("npm:x"))', hidden: true }],
	});
	expect(info.cells[0]?.error).toBeUndefined();
	expect(info.imports).toEqual([
		{
			cell: 0,
			kind: "dynamic",
			source: "npm:x",
			resolved: "https://esm.sh/x",
			bindings: [],
			injections: [],
		},
	]);
});

test("treats Notebook Kit output names as metadata rather than source", () => {
	const info = inspectNotebook({
		cells: [{ id: 1, mode: "html", value: "<b>content</b>", output: '{missing = await import("npm:x")}' }],
	});
	expect(info.cells[0]?.error).toBeUndefined();
	expect(info.imports).toEqual([]);
});

test("inspects constant dynamic import targets and preserves computed targets", () => {
	const info = inspectNotebook({
		cells: [
			{
				id: 1,
				mode: "js",
				value:
					'const a = import(`npm:${"d3"}-array`); const b = import("npm:" + "d3-scale"); const c = import(moduleName);',
			},
			{ id: 2, mode: "ojs", value: 'module = import("example-package/file.js")' },
			{ id: 3, mode: "ojs", value: 'module = import("npm:d3-array")' },
		],
	});
	expect(info.imports.map(({ source, resolved }) => ({ source, resolved }))).toEqual([
		{ source: "npm:d3-array", resolved: "https://esm.sh/d3-array" },
		{ source: "npm:d3-scale", resolved: "https://esm.sh/d3-scale" },
		{ source: null, resolved: null },
		{ source: "example-package/file.js", resolved: "https://esm.sh/example-package/file.js" },
		{ source: "npm:d3-array", resolved: "npm:d3-array" },
	]);
});

test("inspects runtime imports beside erased TypeScript declarations", () => {
	const info = inspectNotebook({
		cells: [
			{
				id: 1,
				mode: "ts",
				value: `
declare function helper(value: string): void;
declare namespace Types { type Name = string; }
declare module "example-package" { import {Shape} from "npm:example-types"; export const shape: Shape; }
import type {Shape} from "npm:example-types";
import {type NumberValue, range} from "npm:d3-array";
const values: number[] = range(3);
`,
			},
		],
	});
	expect(info.cells[0]?.error).toBeUndefined();
	expect(info.imports).toEqual([
		{
			cell: 0,
			kind: "static",
			source: "npm:d3-array",
			resolved: "https://esm.sh/d3-array",
			bindings: [{ imported: "range", local: "range" }],
			injections: [],
		},
	]);
});

test("inspects complete source, imports, attachments, and diagnostics without evaluating cells", () => {
	const info = inspectNotebook(
		{
			title: "Research source",
			cells: [
				{ id: 11, mode: "ojs", value: "rows = FileAttachment('records.csv').csv()" },
				{ id: 12, mode: "ojs", value: "count = rows.length" },
				{ id: 13, mode: "ojs", value: 'import {chart as plot} with {rows as data} from "@example/charts"' },
				{ id: 14, mode: "ts", value: 'const module = (await import("npm:d3-array@3")) as object;' },
				{ id: 15, mode: "ojs", value: "broken = (" },
				{ id: 16, mode: "js", value: "throw new Error('must not evaluate');" },
			],
		},
		{
			keys: ["data", "count"],
			attachments: { "records.csv": { url: "https://example.test/records.csv", mimeType: "text/csv" } },
		},
	);
	expect(info.cells[0]).toMatchObject({
		index: 0,
		id: 11,
		key: "data",
		source: "rows = FileAttachment('records.csv').csv()",
		files: ["records.csv"],
	});
	expect(info.cells[4]?.error).toContain("SyntaxError");
	expect(info.graph.edges).toContainEqual({ from: 11, to: 12, variable: "rows" });
	expect(info.imports).toEqual([
		{
			cell: 2,
			kind: "static",
			source: "@example/charts",
			resolved: "https://observablehq.com/@example/charts",
			bindings: [{ imported: "chart", local: "plot" }],
			injections: [{ imported: "rows", local: "data" }],
		},
		{
			cell: 3,
			kind: "dynamic",
			source: "npm:d3-array@3",
			resolved: "https://esm.sh/d3-array@3",
			bindings: [],
			injections: [],
		},
	]);
	expect(info.attachments).toEqual([
		{ name: "records.csv", url: "https://example.test/records.csv", mimeType: "text/csv", cells: [0] },
	]);
	expect(Object.isFrozen(info.cells[0]?.references)).toBe(true);
});

test("reads hidden native datasets independently of preview capture and leaves unrelated cells unevaluated", async () => {
	const rows = [
		{ x: 1, label: "a" },
		{ x: 2, label: "b" },
	];
	const touched = vi.fn();
	const mount = mountNotebook(
		document.createElement("div"),
		{
			cells: [
				{ id: 1, mode: "ojs", value: "records = sourceRows" },
				{ id: 2, mode: "ojs", value: "count = records.length" },
				{ id: 3, mode: "ojs", value: "unrelated = touched()" },
			],
		},
		{ selection: [1], variables: { sourceRows: rows, touched }, captureState: false },
	);
	mounts.push(mount);
	expect((await mount.read("records")).data).toBe(rows);
	expect((await mount.read("records", { format: "rows", columns: ["x"], offset: 1, limit: 1 })).data).toEqual([
		{ x: 2 },
	]);
	expect(mount.datasets).toContainEqual(
		expect.objectContaining({ cell: 0, name: "records", rowCount: 2, kind: "rows" }),
	);
	expect(mount.inspection?.cells).toHaveLength(3);
	expect(mount.state.inputRevision).toBeNull();
	expect(touched).not.toHaveBeenCalled();
	await expect(mount.read("unrelated")).rejects.toThrow("outside the evaluated selection");
	const descriptor = mount.datasets[0];
	mount.updateVariables({ sourceRows: [{ x: 3, label: "c" }] });
	await expect(mount.read(descriptor, { revision: descriptor.revision })).rejects.toThrow("stale");
	expect((await mount.read("records", { format: "rows" })).data).toEqual([{ x: 3, label: "c" }]);
});

test("reads anonymous results and own data paths without invoking getters", async () => {
	const getter = vi.fn(() => 42);
	const bundle = {
		rows: [{ x: 7 }],
		get secret() {
			return getter();
		},
	};
	const mount = mountNotebook(
		document.createElement("div"),
		{
			cells: [
				{ id: 1, mode: "ojs", value: "bundle" },
				{ id: 2, mode: "ojs", value: "data = bundle" },
			],
		},
		{ variables: { bundle }, captureState: false },
	);
	mounts.push(mount);
	expect((await mount.read({ cell: 0 })).data).toBe(bundle);
	expect((await mount.read({ name: "data", path: ["rows", 0, "x"] })).data).toBe(7);
	getter.mockClear();
	await expect(mount.read({ name: "data", path: ["secret"] })).rejects.toThrow("computed by a getter");
	expect(getter).not.toHaveBeenCalled();
});

test("cancels pending reads on abort, input changes, and disposal", async () => {
	let release!: (value: number) => void;
	const pending = new Promise<number>((resolve) => {
		release = resolve;
	});
	const mount = mountNotebook(
		document.createElement("div"),
		{ cells: [{ id: 1, mode: "ojs", value: "result = await pending + x" }] },
		{ variables: { pending, x: 1 }, captureState: false },
	);
	mounts.push(mount);
	const controller = new AbortController();
	const aborted = mount.read("result", { signal: controller.signal });
	controller.abort();
	await expect(aborted).rejects.toThrow("cancelled");
	const changed = mount.read("result");
	mount.updateVariables({ x: 2 });
	await expect(changed).rejects.toThrow("changed");
	const closed = mount.read("result");
	mount.dispose();
	await expect(closed).rejects.toThrow("cancelled");
	release(10);
});

test("reads declared attachments as exact binary data", async () => {
	const mount = mountNotebook(
		document.createElement("div"),
		{ cells: [] },
		{
			attachments: {
				"payload.bin": {
					url: "data:application/octet-stream;base64,AQID",
					mimeType: "application/octet-stream",
					size: 3,
				},
			},
		},
	);
	mounts.push(mount);
	const result = await mount.read({ attachment: "payload.bin" }, { format: "bytes" });
	expect(result.data).toEqual(new Uint8Array([1, 2, 3]));
	expect(result).toMatchObject({
		cell: null,
		name: "payload.bin",
		format: "bytes",
		mimeType: "application/octet-stream",
	});
	await expect(mount.read({ attachment: "missing.bin" }, { format: "bytes" })).rejects.toThrow("Unknown");
	await expect(mount.read({ attachment: "payload.bin" }, { columns: ["x"] })).rejects.toThrow("projection");
});

test("exposes native controls while cell reads default to their input values", async () => {
	const el = document.createElement("div");
	const mount = mountNotebook(
		el,
		{
			cells: [
				{
					id: 1,
					mode: "ojs",
					value: 'viewof amount = Object.assign(document.createElement("input"), {type: "number", value: "2"})',
				},
			],
		},
		{ captureState: false },
	);
	mounts.push(mount);
	expect((await mount.read({ cell: 0 })).data).toBe(2);
	expect((await mount.read("viewof$amount")).data).toBe(el.querySelector("input"));
	await expect(mount.read({ cell: 0 }, { format: "bytes", columns: ["x"] })).rejects.toThrow("projection");
});

test("rejects dataset descriptors from a different mount", async () => {
	const source = { cells: [{ id: 1, mode: "ojs" as const, value: "rows = [{x: 1}]" }] };
	const first = mountNotebook(document.createElement("div"), source);
	const second = mountNotebook(document.createElement("div"), source);
	mounts.push(first, second);
	await first.read("rows");
	await second.read("rows");
	await expect(second.read(first.datasets[0])).rejects.toThrow("another notebook mount");
});

test("refreshes dataset snapshots across input invalidation, native mutation, and replacement", async () => {
	const rows = [{ x: 1 }];
	const mount = mountNotebook(
		document.createElement("div"),
		{
			cells: [{ id: 1, mode: "ojs", value: "rows = sourceRows" }],
		},
		{ variables: { sourceRows: rows }, captureState: false },
	);
	mounts.push(mount);
	await mount.read("rows");
	const before = mount.datasets;
	expect(mount.datasets).toBe(before);
	expect((await mount.read(before[0])).data).toBe(rows);
	rows.push({ x: 2 });
	mount.updateVariables({ sourceRows: rows });
	expect(mount.datasets).toEqual([]);
	await mount.read("rows");
	expect(mount.datasets[0]?.rowCount).toBe(2);
	expect(mount.datasets[0]?.revision).toBeGreaterThan(before[0].revision);
	expect(before[0]?.rowCount).toBe(1);
	mount.replaceVariables({ sourceRows: [{ x: 3 }] });
	expect(mount.datasets).toEqual([]);
	await mount.read("rows");
	expect(mount.datasets[0]?.rowCount).toBe(1);
	mount.dispose();
	expect(mount.datasets).toEqual([]);
});

test("qualified value selectors preserve anonymous and multi-output identity", async () => {
	const mount = mountNotebook(
		document.createElement("div"),
		{
			cells: [
				{ id: 1, mode: "ojs", value: "42" },
				{ id: 2, value: "const left = 1; const right = 2;" },
			],
		},
		{ captureState: false },
	);
	mounts.push(mount);
	expect((await mount.read({ cell: 0, name: null })).data).toBe(42);
	await expect(mount.read({ cell: 0, name: "" })).rejects.toThrow("outside the evaluated selection");
	await expect(mount.read({ cell: 1 })).rejects.toThrow("The cell defines several variables. Select one by name");
	expect((await mount.read({ cell: 1, name: "right" })).data).toBe(2);
});

test("named lookup retains ambiguity and current values through patches and replacement", async () => {
	const mount = mountNotebook(
		document.createElement("div"),
		{
			cells: [
				{ id: 1, value: "const shared = 1" },
				{ id: 2, value: "const shared = 2" },
			],
		},
		{ variables: { shared: 3 }, captureState: false },
	);
	mounts.push(mount);
	await expect(mount.read("shared")).rejects.toThrow('Several cells define "shared". Select a cell');
	expect((await mount.read({ cell: 0 })).data).toBe(3);
	mount.updateVariables({ shared: 4 });
	expect((await mount.read({ cell: 1, name: "shared" })).data).toBe(4);
	mount.replaceVariables({ shared: 5 });
	await expect(mount.read("shared")).rejects.toThrow('Several cells define "shared". Select a cell');
	expect((await mount.read({ cell: 0, name: "shared" })).data).toBe(5);
	await expect(mount.read("absent")).rejects.toThrow("not defined");
});

test("concurrent discovery waits for all values and cancels independently of individual reads", async () => {
	let release!: (value: Array<number>) => void;
	const pending = new Promise<Array<number>>((resolve) => {
		release = resolve;
	});
	const mount = mountNotebook(
		document.createElement("div"),
		{
			cells: [
				{ id: 1, mode: "ojs", value: "rows = pending" },
				{ id: 2, mode: "ojs", value: "other = [2]" },
			],
		},
		{ variables: { pending }, captureState: false },
	);
	mounts.push(mount);
	const controller = new AbortController();
	const cancelled = mount.discover({ signal: controller.signal });
	const discovery = mount.discover();
	const read = mount.read("rows");
	controller.abort();
	await expect(cancelled).rejects.toThrow("aborted");
	expect((await mount.read("other")).data).toEqual([2]);
	release([1]);
	expect((await read).data).toEqual([1]);
	const catalog = await discovery;
	expect(catalog.pending).toBe(false);
	expect(catalog.errors).toEqual([]);
	expect(catalog.datasets.map((dataset) => dataset.name)).toEqual(["rows", "other"]);
	mount.replaceVariables({ pending: [3] });
	expect((await mount.discover()).pending).toBe(false);
	expect((await mount.read("rows")).data).toEqual([3]);
});

function createGate() {
	let open!: () => void;
	const opened = new Promise<void>((resolve) => {
		open = resolve;
	});
	return { opened, open };
}

test("HTML reads leave out what a superseded run displays", async () => {
	const gates = { next: createGate(), old: createGate() };
	const notebook = evaluateNotebook(
		{
			cells: [
				{ id: 1, mode: "ojs", value: 'x = { yield "old"; await gate("next"); yield "new"; }' },
				{ id: 2, mode: "js", value: 'if (x === "old") await gate(x); display(document.createTextNode(x));' },
			],
		},
		{ variables: { gate: (name: keyof typeof gates) => gates[name].opened } },
	);
	mounts.push(notebook);
	expect((await notebook.read("x")).data).toBe("old");
	gates.next.open();
	await expect.poll(async () => (await notebook.read("x")).data).toBe("new");
	const displayed = notebook.read({ cell: 1 }, { format: "html" });
	// The first run still waits. It displays now, after its input changed.
	gates.old.open();
	expect((await displayed).data).toBe("new");
});

test("a dependent cell names the input that failed", async () => {
	const notebook = evaluateNotebook(
		{
			cells: [
				{ id: 1, mode: "js", value: "const source = missing + 1;" },
				{ id: 2, mode: "js", value: "const total = source * 2;" },
			],
		},
		{ keys: ["source", "total"] },
	);
	mounts.push(notebook);
	await expect(notebook.read("source")).rejects.toThrow(/^missing is not defined$/);
	await expect(notebook.read("total")).rejects.toThrow("source failed: missing is not defined");
});

test("paths index maps, tables, and plain arrays", async () => {
	const notebook = evaluateNotebook({
		cells: [
			{
				id: 1,
				mode: "js",
				value:
					'const groups = new Map([["north", {count: 4}]]); const rows = [{id: 1}, {id: 2}]; const pairs = [[1, 2], [3, 4], [5, 6]];',
			},
		],
	});
	mounts.push(notebook);
	const read = async (name: string, path: Array<string | number>, options = {}) =>
		(await notebook.read({ name, path }, options)).data;
	expect(await read("groups", ["north", "count"])).toBe(4);
	expect(await read("pairs", [], { offset: 1, limit: 1 })).toEqual([[3, 4]]);
	await expect(read("groups", ["south"])).rejects.toThrow('No property "south". This value has north');
	await expect(read("rows", ["id"])).rejects.toThrow("Select it as a column");
	await expect(read("rows", [2])).rejects.toThrow("Index 2 is outside the 2 items");
	await expect(read("rows", [0, "id", "x"])).rejects.toThrow('Cannot read "x" from a number');
});
