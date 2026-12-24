import type { WireCell, WireReadback } from "@pyobservablejs/protocol";
import { isBoolean, isCallable, isObjectValue, isString } from "@pyobservablejs/runtime/values";
import type { RenderProps } from "@anywidget/types";
import { NOTEBOOK_THEMES } from "@pyobservablejs/runtime";
import type {
	AttachmentInfo,
	NotebookInspection,
	Diagnostic,
	DatasetInfo,
	MountOptions,
	NotebookSpec,
	Theme,
	Variables,
} from "@pyobservablejs/runtime";
import { revivePythonValue } from "@pyobservablejs/protocol";
import type { WireRecord, WireValue, WireValues } from "@pyobservablejs/protocol";

export type WireDiagnostics = { revision: number; sequence: number; errors: ReadonlyArray<Diagnostic> };

/** The frontend that wrote a readback field. Every tab that shows one view writes the same model. */
type Published = { publisher: string };

/** One cell's result. The version is the publisher's readback revision that first included it. */
export type WireResult = WireCell & Published & { version: number };

export function resultKey(index: string): `_result_${string}` {
	return `_result_${index}`;
}

export function variableKey(name: string): `_variable:${string}` {
	return `_variable:${name}`;
}

export type WidgetModel = {
	_diagnostics?: WireDiagnostics | Record<string, never>;
	_inspection?: { generation: string; value: NotebookInspection | null } | Record<string, never>;
	_datasets?: { generation: string; values: ReadonlyArray<DatasetInfo> } | Record<string, never>;
	_model_role?: "session";
	_session?: string | null;
	_cell_indexes?: Array<number> | null;
	_capture_state?: WireValue;
	_source?: string;
	_spec?: NotebookSpec;
	theme?: WireValue;
	_attachments?: Record<string, AttachmentInfo>;
	_variable_names?: Array<string>;
	[variable: `_variable:${string}`]: WireValue | undefined;
	_view_values?: WireValues;
	/** Names the variables that changed. Their fields arrive in an earlier message. */
	_variable_update?: {
		seq?: number;
		kind?: "set" | "replace";
		names?: Array<string>;
	};
	_readback?: Omit<WireReadback, "results"> & Published & { results: Record<string, number> };
	[result: `_result_${string}`]: WireResult | undefined;
	_options?: {
		show_source?: boolean;
	};
	_cell_keys?: Array<string>;
};

export type AnyWidgetModel = RenderProps<WidgetModel>["model"];

export const SESSION_MODEL_CHANGE_EVENTS = [
	"change:_source",
	"change:_spec",
	"change:_attachments",
	"change:_options",
	"change:_cell_keys",
] as const;

export const VIEW_MODEL_CHANGE_EVENTS = ["change:_session", "change:_cell_indexes"] as const;

export function isRecord<Value>(value: Value): value is Value & WireRecord {
	return isObjectValue(value) && !isCallable(value) && !Array.isArray(value);
}

export function readCaptureState(model: AnyWidgetModel): boolean {
	const value = model.get("_capture_state");
	if (value === undefined) {
		return true;
	}
	if (!isBoolean(value)) {
		throw new Error("NotebookView capture state must be a boolean");
	}
	return value;
}

/** Decode the named variables from their own model fields. */
export function readVariables(model: AnyWidgetModel, names: ReadonlyArray<string>): Variables {
	return Object.fromEntries(names.map((name) => [name, revivePythonValue(model.get(variableKey(name)))]));
}

export function readNotebookSource(model: AnyWidgetModel): string | NotebookSpec {
	const source = model.get("_source");
	return source?.trim() ? source : (model.get("_spec") ?? {});
}

export function readNotebookOptions(model: AnyWidgetModel): MountOptions {
	return {
		attachments: model.get("_attachments") ?? {},
		variables: readVariables(model, model.get("_variable_names") ?? []),
		showSource: model.get("_options")?.show_source === true,
		theme: readNotebookTheme(model),
		keys: readCellKeys(model),
	};
}

function isNotebookTheme<Value>(value: Value): value is Value & (typeof NOTEBOOK_THEMES)[number] {
	return isString(value) && NOTEBOOK_THEMES.some((theme) => theme === value);
}

/** The notebook's theme, or null for one that continues the page around it. */
export function readNotebookTheme(model: AnyWidgetModel): Theme | null {
	const theme = model.get("theme");
	if (isNotebookTheme(theme)) {
		return theme;
	}
	if (isRecord(theme) && isNotebookTheme(theme.light) && isNotebookTheme(theme.dark)) {
		return { light: theme.light, dark: theme.dark };
	}
	return null;
}

export function readNotebookSessionRef(model: AnyWidgetModel): string {
	const sessionRef = model.get("_session");
	if (!isString(sessionRef) || !sessionRef) {
		throw new Error("NotebookView has no Notebook session reference");
	}
	return sessionRef;
}

export function readSelectedCellIndexes(model: AnyWidgetModel): Set<number> | null {
	const rawIndexes = model.get("_cell_indexes");
	if (rawIndexes === null) {
		return null;
	}
	if (!Array.isArray(rawIndexes)) {
		throw new Error("NotebookView cell indexes must be an array or null");
	}
	if (rawIndexes.length === 0) {
		throw new Error("NotebookView cell indexes must not be empty");
	}
	const indexes = new Set<number>();
	for (const value of rawIndexes) {
		if (!Number.isInteger(value) || value < 0) {
			throw new Error("NotebookView cell indexes must be non-negative integers");
		}
		if (indexes.has(value)) {
			throw new Error("NotebookView cell indexes must be unique");
		}
		indexes.add(value);
	}
	return indexes;
}

function readCellKeys(model: AnyWidgetModel): Array<string> {
	const value = model.get("_cell_keys");
	if (!Array.isArray(value)) {
		return [];
	}
	return value.map((item) => (isString(item) ? item : ""));
}

export function readWireValues(value: WireValues | WireValue | undefined): WireValues {
	if (!isRecord(value)) {
		return {};
	}
	return Object.fromEntries(
		Object.entries(value).filter((entry): entry is [string, WireValue] => entry[1] !== undefined),
	);
}
