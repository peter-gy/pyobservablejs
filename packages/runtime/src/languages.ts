import { parseJavaScript } from "@observablehq/notebook-kit";
import type { Cell, Notebook } from "@observablehq/notebook-kit";
import { parseCell } from "@observablehq/parser";
import type { NotebookOrigin } from "./source";

/** ObservableHQ's names for the module languages, in the order that a cell is tried. */
const MODULE_LANGUAGES = [
	["mjs", "js"],
	["ts", "ts"],
	["tsx", "tsx"],
] as const;
type ModuleLanguage = (typeof MODULE_LANGUAGES)[number][1];

const GRAPH = /^\s*(?:strict\s+)?(?:di)?graph(?:\s+(?:[\w.-]+|"[^"]*"))?\s*\{/i;
const NOTEBOOK_REFERENCE = /^(?:@[\w-]+\/[\w-]+(?:\/\d+)?|(?:d\/)?[0-9a-f]{16})(?:@\d+)?$/;

/**
 * Restore the languages that an ObservableHQ document lost. Its records label
 * every kind of JavaScript cell `js`, which the Python adapter maps to `ojs`, and
 * name the lost languages once for the whole notebook. The syntax of a cell tells
 * them apart. Code that is valid in both kinds of language takes the kind that
 * more of the other cells need.
 */
export function restoreLanguages(notebook: Notebook, { modes = [] }: NotebookOrigin = {}): Notebook {
	const languages = MODULE_LANGUAGES.flatMap(([name, mode]) => (modes.includes(name) ? [mode] : []));
	const hasGraphs = modes.includes("dot");
	if (!languages.length && !hasGraphs) {
		return notebook;
	}
	const candidates = notebook.cells.map(({ mode, value }): ReadonlyArray<Cell["mode"]> => {
		if (mode !== "ojs" || !value.trim()) {
			return [mode];
		}
		if (hasGraphs && GRAPH.test(value)) {
			return ["dot"];
		}
		const observable = observableJavaScript(value);
		const module = observable === "only" ? undefined : languages.find((language) => isModule(value, language));
		if (observable === "never") {
			// The first language reports the syntax error of a cell that is in none of them.
			return [module ?? languages[0] ?? "ojs"];
		}
		return module ? ["ojs", module] : ["ojs"];
	});
	const decided = candidates.flatMap((options, index) =>
		options.length === 1 && notebook.cells[index].mode === "ojs" ? options : [],
	);
	const needObservable = decided.filter((mode) => mode === "ojs").length;
	const preferred = decided.length - needObservable > needObservable ? -1 : 0;
	const cells = notebook.cells.map((cell, index) => ({ ...cell, mode: candidates[index].at(preferred) ?? cell.mode }));
	return { ...notebook, cells };
}

/** Whether a cell can be Observable JavaScript, and whether it can be anything else. */
function observableJavaScript(source: string): "only" | "possible" | "never" {
	const cell = parsed(() => parseCell(source));
	if (!cell) {
		return "never";
	}
	if (cell.body?.type === "ImportDeclaration") {
		// Module languages import packages and `observable:` notebooks with this syntax.
		return NOTEBOOK_REFERENCE.test(String(cell.body.source.value)) ? "only" : "never";
	}
	// Functions and classes carry their own names in every language.
	if (cell.id && !(cell.body && "id" in cell.body && cell.body.id === cell.id)) {
		return "only";
	}
	return cell.references.some(({ name }) => name === "display" || name === "view") ? "never" : "possible";
}

function isModule(source: string, language: ModuleLanguage): boolean {
	return parsed(() => parseJavaScript(source, language)) !== undefined;
}

function parsed<Result>(parse: () => Result): Result | undefined {
	try {
		return parse();
	} catch (error) {
		if (error instanceof SyntaxError) {
			return undefined;
		}
		throw error;
	}
}
