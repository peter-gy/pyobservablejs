import { expect, test } from "vite-plus/test";
import { inspectNotebook } from "../src";
import { embedImports, moduleUrl } from "../src/local-modules";

function code(source: string) {
	return { url: `data:text/javascript;base64,${btoa(source)}` };
}

const files = {
	"lib/chart.js": code(
		'import {scale} from "./scale.js"; export {format} from "../format.js"; export const x = scale;',
	),
	"lib/scale.js": code('export const scale = 2; // import "./missing.js"'),
	"format.js": code("export const format = String;"),
	"remote.js": { url: "https://example.test/remote.js" },
};

test("embeds local modules with the modules that they import", async () => {
	const chart: unknown = await import(/* @vite-ignore */ moduleUrl("./lib/chart.js", files) ?? "");
	expect(chart).toMatchObject({ x: 2, format: String });
	expect(moduleUrl("./remote.js", files)).toBe("https://example.test/remote.js");
	expect(moduleUrl("./absent.js", files)).toBeNull();
	expect(moduleUrl("npm:d3", files)).toBeNull();
});

test("reports the modules that a notebook still needs", () => {
	const source = {
		cells: [
			{
				id: 1,
				mode: "js" as const,
				value: 'import {x} from "./lib/chart.js"; const file = FileAttachment("rows.csv");',
			},
			{ id: 2, mode: "ojs" as const, value: 'import("./format.js")' },
		],
	};
	const missing = (attachments: Record<string, { url: string }>) => inspectNotebook(source, { attachments }).missing;
	expect(missing({})).toEqual(["rows.csv", "lib/chart.js", "format.js"]);
	expect(missing({ "lib/chart.js": files["lib/chart.js"] })).toEqual(["rows.csv", "format.js", "lib/scale.js"]);
	expect(missing(files)).toEqual(["rows.csv"]);
});

test("embeds the dynamic imports of a compiled cell", () => {
	const body = 'async function(name) { await import("./format.js"); return import(name) ?? import("./absent.js"); }';
	const url = moduleUrl("./format.js", files);
	expect(embedImports(body, files)).toBe(body.replace('"./format.js"', JSON.stringify(url)));
});

test("rejects modules that import each other", () => {
	const circular = { "a.js": code('import "./b.js"'), "b.js": code('import "./a.js"') };
	expect(() => moduleUrl("./a.js", circular)).toThrow("Circular import");
});
