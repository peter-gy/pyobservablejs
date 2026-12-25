import { deserialize } from "@observablehq/notebook-kit";
import type { Cell } from "@observablehq/notebook-kit";
import type { NormalizedNotebook, NotebookOrigin, SourceOptions } from "./source";
import { themeAttribute } from "./theme";
import { isNumber, isObjectValue, isString } from "./value-kind";

const PROFILE_ATTRIBUTE = "data-pyobservablejs-runtime-profile";
const ORIGIN_ATTRIBUTE = "data-pyobservablejs-origin";
const KEY_ATTRIBUTE = "data-pyobservablejs-key";

const CELL = /<script\b[^>]*>[^]*?<\/script/gi;
const COMMENT = "<!--";
const GUARDED_COMMENT = "<!\uE000--";

/** Script types by cell mode, as Notebook Kit writes them. */
const SCRIPT_TYPES: Record<Cell["mode"], string> = {
	js: "module",
	ts: "text/x-typescript",
	tsx: "text/x-tsx",
	ojs: "application/vnd.observable.javascript",
	md: "text/markdown",
	html: "text/html",
	tex: "application/x-tex",
	dot: "text/vnd.graphviz",
	sql: "application/sql",
	"sql.view": "application/sql+view",
	node: "application/vnd.node.javascript",
	python: "text/x-python",
	r: "text/x-r",
};

/** Read Notebook Kit HTML with the metadata that `writeNotebookHtml` adds to it. */
export function readNotebookHtml(source: string, options: SourceOptions = {}): NormalizedNotebook {
	const document = parsePage(source);
	const root = document.querySelector("notebook");
	if (!root) {
		throw new Error("The source has no <notebook> element");
	}
	const profile = root.getAttribute(PROFILE_ATTRIBUTE) ?? options.runtimeProfile ?? "notebook-kit";
	if (profile !== "observable" && profile !== "notebook-kit") {
		throw new Error(`Unknown notebook runtime profile: ${profile}`);
	}
	const origin = root.getAttribute(ORIGIN_ATTRIBUTE);
	const notebook = deserialize(source, { parser: { parseFromString: () => document } });
	const scripts = Array.from(document.querySelectorAll("notebook script"));
	return {
		notebook: {
			...notebook,
			cells: notebook.cells.map((cell, index) => {
				const since = scripts[index].getAttribute("since");
				return since ? { ...cell, since: new Date(since) } : cell;
			}),
		},
		keys: scripts.map((script) => script.getAttribute(KEY_ATTRIBUTE) ?? ""),
		theme: root.getAttribute("theme")?.trim() ? (notebook.theme ?? null) : null,
		runtimeProfile: profile,
		origin: origin ? parseNotebookOrigin(JSON.parse(origin)) : options.origin,
		attachments: {},
	};
}

/**
 * Write a definition as Notebook Kit HTML. Notebook Kit's own serializer needs a
 * DOM, names a theme for every notebook, and drops `since`.
 */
export function writeNotebookHtml({ notebook, keys, theme, runtimeProfile, origin }: NormalizedNotebook): string {
	const root = attributes({
		theme: theme && themeAttribute(theme),
		[PROFILE_ATTRIBUTE]: runtimeProfile === "observable" ? runtimeProfile : null,
		[ORIGIN_ATTRIBUTE]: origin ? JSON.stringify(origin) : null,
	});
	const cells = notebook.cells.map((cell, index) => {
		const script = attributes({
			id: String(cell.id),
			type: SCRIPT_TYPES[cell.mode],
			[KEY_ATTRIBUTE]: keys[index],
			pinned: cell.pinned,
			hidden: cell.hidden,
			database: cell.database,
			format: cell.format,
			output: cell.output,
			since: cell.since?.toJSON(),
		});
		const lines = cell.value.replaceAll(/<(?=\\*\/script(?:\s|>|$))/gi, "<\\").split(/\r\n?|\n/);
		return `  <script${script}>\n${lines.map((line) => `    ${line}`).join("\n")}\n  </script>`;
	});
	const lines = [
		"<!doctype html>",
		`<notebook${root}>`,
		`  <title>${escapeText(notebook.title)}</title>`,
		...cells,
		"</notebook>",
	];
	return `${lines.join("\n")}\n`;
}

/** Cells escape every `</script`, yet HTML ignores the end tag of a cell that holds a comment with a `<script>`. */
function parsePage(source: string): Document {
	const guarded = source.replaceAll(CELL, (cell) => cell.replaceAll(COMMENT, GUARDED_COMMENT));
	const document = new DOMParser().parseFromString(guarded, "text/html");
	if (guarded !== source) {
		for (const cell of document.querySelectorAll("notebook script")) {
			cell.textContent = cell.textContent.replaceAll(GUARDED_COMMENT, COMMENT);
		}
	}
	return document;
}

function attributes(values: Record<string, string | boolean | null | undefined>): string {
	return Object.entries(values)
		.filter(([, value]) => value)
		.map(([name, value]) => ` ${name}="${isString(value) ? escapeText(value) : ""}"`)
		.join("");
}

function escapeText(text: string): string {
	return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll('"', "&quot;");
}

function parseNotebookOrigin<Value>(value: Value): NotebookOrigin {
	if (!isObjectValue(value) || Array.isArray(value)) {
		throw new Error("Notebook origin must be an object");
	}
	const id = "id" in value ? value.id : undefined;
	const version = "version" in value ? value.version : undefined;
	const format = "format" in value ? value.format : undefined;
	if (id !== null && id !== undefined && !isString(id)) {
		throw new Error("Notebook origin id must be a string");
	}
	if (version !== null && version !== undefined && !(isNumber(version) && Number.isSafeInteger(version))) {
		throw new Error("Notebook origin version must be an integer");
	}
	if (format !== undefined && format !== "classic" && format !== "notebook-kit") {
		throw new Error("Unknown notebook source format");
	}
	const entries = Object.entries("resolutions" in value && isObjectValue(value.resolutions) ? value.resolutions : {});
	const resolutions = Object.fromEntries(entries.filter((entry): entry is [string, string] => isString(entry[1])));
	return { id, version, format, resolutions };
}
