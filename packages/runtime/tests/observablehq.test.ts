import { expect, test } from "vite-plus/test";
import { inspectNotebook } from "../src";
import type { ObservableDocument } from "../src";
import { readObservableDocument } from "../src/observablehq";

type Node = NonNullable<ObservableDocument["nodes"]>[number];

const reading = (document: object) => () => readObservableDocument(document);

function cells(...nodes: Array<Node>) {
	return inspectNotebook({ document: { nodes } }).cells;
}

function lossy(modes: Array<string>, ...nodes: Array<Node>): ObservableDocument {
	return {
		nodes,
		resolutions: [
			{ type: "stdlib", specifier: "stdlib", value: "2" },
			...modes.map((specifier) => ({ type: "unsupported_mode", specifier, value: "js" })),
		],
	};
}

test("reads classic nodes with their library, files, and pinned imports", () => {
	const { notebook, keys, ...definition } = readObservableDocument({
		id: "0123456789abcdef",
		version: 42,
		title: "Report",
		nodes: [
			{ id: 8, mode: null, value: "chart = rows.length", pinned: true },
			{ id: 3, mode: "md", name: "caption", value: "Results" },
			{ mode: "md", name: "caption", value: "Again" },
		],
		files: [{ name: "rows.csv", download_url: "https://a.test/1", create_time: "2020-01-01T00:00:00Z" }],
		resolutions: [{ type: "notebook", specifier: "@a/b", value: "abcdef0123456789@12" }],
	});
	expect(notebook.title).toBe("Report");
	expect(notebook.cells.map(({ id, mode, pinned, output }) => ({ id, mode, pinned, output }))).toEqual([
		{ id: 8, mode: "ojs", pinned: true, output: undefined },
		{ id: 3, mode: "md", pinned: false, output: "caption" },
		{ id: 1, mode: "md", pinned: false, output: "caption" },
	]);
	expect(keys).toEqual(["cell-8", "caption", "cell-1"]);
	expect(definition).toEqual({
		theme: null,
		runtimeProfile: "observable",
		origin: {
			id: "0123456789abcdef",
			version: 42,
			format: "classic",
			resolutions: { "@a/b": "abcdef0123456789@12" },
		},
		attachments: { "rows.csv": { url: "https://a.test/1", lastModified: 1_577_836_800_000 } },
	});
});

test("reads Notebook Kit cells with their own languages and library", () => {
	const document = {
		body: {
			stdlib: "1",
			theme: "light-dark(air, ink)",
			cells: [
				{ id: 0, value: "const x = 1;" },
				{ id: 1, mode: "ts" as const, value: "const z: number = 3;", output: "" },
			],
			files: [{ name: "data.csv", href: "https://a.test/data.csv", type: "text/csv", size: 12 }],
		},
	};
	const { notebook, keys, theme, runtimeProfile, attachments } = readObservableDocument(document);
	expect(notebook.cells.map(({ id, mode, output }) => [id, mode, output])).toEqual([
		[2, "js", undefined],
		[1, "ts", undefined],
	]);
	expect(keys).toEqual(["cell-2", "cell-1"]);
	expect(theme).toEqual({ light: "air", dark: "ink" });
	expect(runtimeProfile).toBe("observable");
	expect(attachments).toEqual({ "data.csv": { url: "https://a.test/data.csv", mimeType: "text/csv", size: 12 } });
});

test("restores lost languages and leaves agent messages out", () => {
	const document = lossy(
		["chat", "mjs", "think", "ts", "tool"],
		{ value: "Chart the sales", data: { agent: false, attachments: [] } },
		{ value: "The data starts in 2020.", data: { agent: true } },
		{ value: "const sales: number[] = [1, 2];", data: { agent: true, tool: {} } },
		{ value: "const total = 3;", data: { agent: true } },
		{ value: "Plot.plot({marks: []})", data: { agent: true } },
		{ value: "chart = 5", data: { agent: true } },
		{ value: "// Draw the chart\ndisplay(total)", data: { agent: true } },
	);
	expect(readObservableDocument(document).notebook.cells.map(({ mode }) => mode)).toEqual([
		"ts",
		"js",
		"js",
		"ojs",
		"js",
	]);
});

test("queries table nodes in one cell", () => {
	const [table, file, empty] = cells(
		{
			mode: "table",
			data: {
				source: { type: "cell", name: "rows" },
				operations: {
					filter: [
						{
							operands: [
								{ type: "column", value: "day" },
								{ type: "date", value: "2026-01-02" },
							],
						},
					],
					derive: [{ value: "row.n * 2" }],
				},
			},
		},
		{
			mode: "table",
			name: "worldbank",
			data: { source: { type: "FileAttachment", name: "wb.csv" }, display: { mode: "none" } },
		},
		{ mode: "table", data: {} },
	);
	expect(table.source).toContain('__query(rows, _operations, invalidation, "rows")');
	expect(table.source).toContain('operands[1].value = new Date("2026-01-02")');
	expect(table.source).toContain("(row) => (\nrow.n * 2\n)");
	expect(file).toMatchObject({
		key: "worldbank",
		hidden: true,
		defines: ["worldbank"],
		files: ["wb.csv"],
		error: null,
	});
	expect(empty.source).toContain("__query([], _operations, invalidation)");
});

test("plots chart nodes with their channels and options", () => {
	const [chart, file, empty] = cells(
		{
			mode: "chart",
			name: "life",
			data: {
				source: { type: "cell", name: "rows" },
				config: {
					x: { type: "field", value: "year" },
					y: { type: "field", value: "life", reduce: "mean" },
					fx: { type: "undefined" },
					mark: { type: "constant", value: "bar" },
					options: { x: { grid: true } },
				},
			},
		},
		{
			mode: "chart",
			data: { source: { type: "FileAttachment", name: "A.CSV" }, config: { x: { type: "field", value: "a" } } },
		},
		{ mode: "chart", data: { config: { x: { type: "undefined" } } } },
	);
	expect(chart.source).toBe(
		'life = Plot.auto(await rows, {"x":"year","y":{"value":"life","reduce":"mean"},"mark":"bar"}).plot({"x":{"grid":true}})',
	);
	expect(file.source).toBe('Plot.auto(await FileAttachment("A.CSV").csv({typed: "auto"}), {"x":"a"}).plot()');
	expect(empty.source).toBe("undefined");
});

test.each([
	[{ type: "cell", name: "données" }, "var:données"],
	[{ type: "FileAttachment", name: "chinook.db" }, "file:chinook.db"],
	[{ type: "DatabaseClient", name: "aj-server" }, "aj-server"],
	[undefined, null],
])("names the database of a SQL node that reads %j", (source, database) => {
	const [cell] = cells({ mode: "sql", name: "total", value: "select 1", data: { source, display: { mode: "none" } } });
	expect(cell).toMatchObject({ key: "total", mode: "sql", output: "total", database, hidden: true });
});

test("treats null fields as absent", () => {
	const document = JSON.parse(
		'{"title":null,"resolutions":null,"cells":[{"id":1,"mode":null,"value":null,"pinned":null,"since":null,"database":null}]}',
	);
	expect(inspectNotebook({ document })).toMatchObject({
		title: "Untitled",
		cells: [{ mode: "js", source: "", pinned: false, since: null, database: null, error: null }],
	});
	expect(cells({ mode: "table", data: { operations: { filter: null, derive: null } } })[0].error).toBeNull();
});

test("rejects records that are no notebook", () => {
	expect(reading({})).toThrow("either nodes or cells");
	expect(reading({ nodes: [{ value: 1 }] })).toThrow("source as text");
	expect(reading({ cells: [], files: [{}] })).toThrow("a name and a URL");
	expect(reading({ nodes: [], stdlib: "3" })).toThrow("Unknown Observable standard library: 3");
});
