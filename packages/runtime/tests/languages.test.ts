import { toNotebook } from "@observablehq/notebook-kit";
import { expect, test } from "vite-plus/test";
import { restoreLanguages } from "../src/languages";

function restore(modes: Array<string>, ...sources: Array<string>) {
	const cells = sources.map((value, index) => ({ id: index + 1, mode: "ojs" as const, value }));
	return restoreLanguages(toNotebook({ cells }), { modes }).cells.map((cell) => cell.mode);
}

test("gives each cell the first lost language that parses it", () => {
	expect(
		restore(
			["mjs", "ts", "tsx"],
			"const a = 1;",
			"const b: number = a;",
			"const c = <b>{b}</b>;",
			"viewof d = Inputs.range()",
			"e = a + 1",
		),
	).toEqual(["js", "ts", "tsx", "ojs", "ojs"]);
});

test("gives code of either kind the language that most other cells need", () => {
	const shared = "function double(x) { return x * 2; }";
	expect(restore(["ts"], shared, "const a = 1;")).toEqual(["ts", "ts"]);
	expect(restore(["ts"], shared, "a = 1", "b = 2", "const c = 1;")).toEqual(["ojs", "ojs", "ojs", "ts"]);
});

test("tells notebook imports from package imports", () => {
	expect(
		restore(
			["mjs"],
			'import {Scrubber} from "@mbostock/scrubber"',
			'import {value} from "0123456789abcdef@12"',
			'import {rollup} from "d3-array"',
			'import {map} from "observable:@user/notebook"',
		),
	).toEqual(["ojs", "ojs", "js", "js"]);
});

test("treats calls of display and view as module code", () => {
	expect(restore(["ts"], "display(answer)", "a = 1", "b = 2")).toEqual(["ts", "ojs", "ojs"]);
	expect(restore(["ts"], "viewof mode = Inputs.select([display])", "const a = 1;")).toEqual(["ojs", "ts"]);
});

test("reports the syntax error of a cell in no language", () => {
	expect(restore(["mjs", "ts"], "const a = ;")).toEqual(["js"]);
});

test("keeps the modes of a document that lost none", () => {
	expect(restore([], "const a = 1;")).toEqual(["ojs"]);
	expect(restore(["chat"], "const a = 1;")).toEqual(["ojs"]);
	expect(restore(["dot"], "digraph { a -> b }", "a = 1")).toEqual(["dot", "ojs"]);
	expect(restore(["dot"], 'strict graph "g" {\n a -- b }', "graph = ({nodes: []})", "graph.nodes")).toEqual([
		"dot",
		"ojs",
		"ojs",
	]);
});
