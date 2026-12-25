import { deserialize, toNotebook } from "@observablehq/notebook-kit";
import type { Notebook, NotebookSpec } from "@observablehq/notebook-kit";
import type { AttachmentInfo } from "./attachment-info";
import { restoreLanguages } from "./languages";
import type { Theme } from "./themes";
import { isArray, isNumber, isObjectValue, isString } from "./value-kind";

export type RuntimeProfile = "notebook-kit" | "observable";

export type NotebookOrigin = {
	id?: string | null;
	version?: number | null;
	format?: "classic" | "notebook-kit";
	resolutions?: Readonly<Record<string, string>>;
	/** Cell languages that the document lost, by ObservableHQ's names. */
	modes?: ReadonlyArray<string>;
};

export type NotebookSource = {
	source: string | NotebookSpec;
	origin?: NotebookOrigin;
	runtimeProfile?: RuntimeProfile;
	attachments?: Record<string, AttachmentInfo>;
	baseUrl?: string;
};

export type ResolveNotebook = (specifier: string, options: { signal: AbortSignal }) => Promise<NotebookSource>;

export type NormalizedNotebook = {
	notebook: Notebook;
	/** The theme that the source names, since Notebook Kit fills in a default. */
	theme: Theme | null;
	runtimeProfile: RuntimeProfile;
	origin?: NotebookOrigin;
};

type SourceOptions = { runtimeProfile?: RuntimeProfile; origin?: NotebookOrigin };

export function normalizeNotebook(source: string | NotebookSpec, options: SourceOptions = {}): NormalizedNotebook {
	if (!isString(source)) {
		return {
			notebook: restoreLanguages(toNotebook(source), options.origin),
			theme: source.theme ?? null,
			runtimeProfile: options.runtimeProfile ?? "notebook-kit",
			origin: options.origin,
		};
	}
	const document = parseNotebookPage(source);
	const root = document.querySelector("notebook");
	const profile = root?.getAttribute("data-pyobservablejs-runtime-profile") ?? options.runtimeProfile ?? "notebook-kit";
	if (profile !== "observable" && profile !== "notebook-kit") {
		throw new Error(`Unknown notebook runtime profile: ${profile}`);
	}
	const encodedOrigin = root?.getAttribute("data-pyobservablejs-origin");
	const origin = encodedOrigin ? parseNotebookOrigin(JSON.parse(encodedOrigin)) : options.origin;
	const notebook = deserialize(source, { parser: { parseFromString: () => document } });
	return {
		notebook: restoreLanguages(notebook, origin),
		theme: root?.getAttribute("theme")?.trim() ? (notebook.theme ?? null) : null,
		runtimeProfile: profile,
		origin,
	};
}

const CELL = /<script\b[^>]*>[^]*?<\/script/gi;
const COMMENT = "<!--";
const GUARDED_COMMENT = "<!\uE000--";

/**
 * Parse Notebook Kit HTML. Its cells escape every `</script`, yet HTML ignores the
 * end tag of a cell that holds a comment with a `<script>`, so comments are guarded.
 */
function parseNotebookPage(source: string): Document {
	const guarded = source.replaceAll(CELL, (cell) => cell.replaceAll(COMMENT, GUARDED_COMMENT));
	const document = new DOMParser().parseFromString(guarded, "text/html");
	if (guarded !== source) {
		for (const cell of document.querySelectorAll("notebook script")) {
			cell.textContent = cell.textContent.replaceAll(GUARDED_COMMENT, COMMENT);
		}
	}
	return document;
}

export function parseNotebookOrigin<Value>(value: Value): NotebookOrigin {
	if (!isObjectValue(value) || Array.isArray(value)) {
		throw new Error("Notebook origin must be an object");
	}
	const id = "id" in value ? value.id : undefined;
	const version = "version" in value ? value.version : undefined;
	const format = "format" in value ? value.format : undefined;
	if (id !== null && id !== undefined && !isString(id)) {
		throw new Error("Notebook origin id must be a string");
	}
	if (
		version !== null &&
		version !== undefined &&
		(!isNumber(version) || !Number.isSafeInteger(version) || version < 0)
	) {
		throw new Error("Notebook origin version must be a nonnegative integer");
	}
	if (format !== undefined && format !== "classic" && format !== "notebook-kit") {
		throw new Error("Unknown notebook source format");
	}
	const resolutions: Record<string, string> = {};
	if ("resolutions" in value) {
		if (!isObjectValue(value.resolutions) || Array.isArray(value.resolutions)) {
			throw new Error("Notebook resolutions must be an object");
		}
		for (const [name, resolution] of Object.entries(value.resolutions)) {
			if (!isString(resolution)) {
				throw new Error("Notebook resolution must be a string");
			}
			Object.defineProperty(resolutions, name, { value: resolution, enumerable: true });
		}
	}
	const modes = "modes" in value ? value.modes : [];
	if (!isArray(modes) || !modes.every(isString)) {
		throw new Error("Notebook modes must be strings");
	}
	return { id, version, format, resolutions, modes };
}
