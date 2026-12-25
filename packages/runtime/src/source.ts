import { toNotebook } from "@observablehq/notebook-kit";
import type { CellSpec, Notebook, NotebookSpec } from "@observablehq/notebook-kit";
import { attachmentName } from "./attachment-info";
import type { AttachmentInfo } from "./attachment-info";
import { readNotebookHtml, writeNotebookHtml } from "./html";
import { readObservableDocument } from "./observablehq";
import type { ObservableDocument } from "./observablehq";
import type { Theme } from "./theme";
import { isObjectValue, isString } from "./value-kind";

export type RuntimeProfile = "notebook-kit" | "observable";

/** The ObservableHQ document behind a notebook. */
export type NotebookOrigin = {
	id?: string | null;
	version?: number | null;
	format?: "classic" | "notebook-kit";
	/** Pinned notebook references by the reference that a cell imports. */
	resolutions?: Readonly<Record<string, string>>;
};

/** A Notebook Kit cell with the key that identifies it to readers of the notebook. */
export type NotebookCellSpec = CellSpec & { key?: string | null };
export type NotebookDefinition = Omit<NotebookSpec, "cells"> & { cells?: Array<NotebookCellSpec> };

/** Notebook Kit HTML, a specification, or a record of the ObservableHQ document API. */
export type NotebookInput = string | NotebookDefinition | { document: ObservableDocument };

export type NotebookSource = {
	source: NotebookInput;
	origin?: NotebookOrigin;
	runtimeProfile?: RuntimeProfile;
	attachments?: Record<string, AttachmentInfo>;
	baseUrl?: string;
};

/**
 * Finds an imported notebook. `reference` names the pinned revision, if the
 * importing document pins one, and `requested` is what the cell imports.
 */
export type ResolveNotebook = (
	reference: string,
	options: { requested: string; signal: AbortSignal },
) => Promise<NotebookSource>;

export type NormalizedNotebook = {
	notebook: Notebook;
	/** Cell keys in notebook order, empty for anonymous cells. */
	keys: ReadonlyArray<string>;
	/** The theme that the source names, since Notebook Kit fills in a default. */
	theme: Theme | null;
	runtimeProfile: RuntimeProfile;
	origin?: NotebookOrigin;
	/** Files that the source or the host provides. */
	attachments: Readonly<Record<string, AttachmentInfo>>;
};

export type SourceOptions = Omit<NotebookSource, "source" | "baseUrl">;

/** Read any kind of notebook source into one definition. */
export function normalizeNotebook(source: NotebookInput, options: SourceOptions = {}): NormalizedNotebook {
	const normalized = readSource(source, options);
	assertDistinctCells(normalized);
	const attachments = Object.entries({ ...normalized.attachments, ...options.attachments });
	return {
		...normalized,
		attachments: Object.fromEntries(attachments.map(([name, info]) => [attachmentName(name), info])),
	};
}

/** Whether the source is an ObservableHQ document. */
export function isDocument(source: NotebookInput): source is { document: ObservableDocument } {
	return isObjectValue(source) && "document" in source;
}

function readSource(source: NotebookInput, options: SourceOptions): NormalizedNotebook {
	if (isString(source)) {
		return readNotebookHtml(source, options);
	}
	if (isDocument(source)) {
		return readObservableDocument(source.document);
	}
	return {
		notebook: toNotebook(source),
		keys: source.cells?.map(({ key }) => key ?? "") ?? [],
		theme: source.theme ?? null,
		runtimeProfile: options.runtimeProfile ?? "notebook-kit",
		origin: options.origin,
		attachments: {},
	};
}

function assertDistinctCells({ notebook, keys }: NormalizedNotebook): void {
	const ids = new Set<number>();
	for (const { id } of notebook.cells) {
		if (!Number.isSafeInteger(id) || id < 1 || ids.has(id)) {
			throw new Error(`Notebook cell ids must be unique positive integers: ${id}`);
		}
		ids.add(id);
	}
	const seen = new Set<string>();
	for (const key of keys) {
		if (key && seen.has(key)) {
			throw new Error(`Notebook cell keys must be unique: ${key}`);
		}
		seen.add(key);
	}
}

/** Convert any notebook source to Notebook Kit HTML. HTML itself stays as its author wrote it. */
export function notebookHtml(source: NotebookInput, options?: SourceOptions): string {
	return isString(source) ? source : writeNotebookHtml(normalizeNotebook(source, options));
}
