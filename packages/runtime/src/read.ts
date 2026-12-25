import { attachmentName } from "./attachment-info";
import { createFileAttachment } from "./attachments";
import type { AttachmentRegistry } from "./attachments";
import { describeDataset, readDataset } from "./datasets";
import type { DatasetDescription } from "./datasets";
import type { NotebookInspection } from "./inspection";
import { StaleValueError } from "./notebook-values";
import type { NotebookValues, ValueSelector } from "./notebook-values";
import { isArray, isNumber, isObjectValue, isString, javaScriptKind } from "./value-kind";
import { ownProperty, runtimeValue } from "./values";
import type { RuntimeValue } from "./values";

export type ReadSelector = ValueSelector | { attachment: string };
export type ReadOptions = {
	format?: "native" | "rows" | "arrow" | "bytes" | "html";
	columns?: ReadonlyArray<string>;
	offset?: number;
	limit?: number;
	revision?: number;
	signal?: AbortSignal;
};
export type NotebookRead = Readonly<{
	cell: number | null;
	name: string | null;
	revision: number;
	format: NonNullable<ReadOptions["format"]>;
	data: RuntimeValue;
	dataset?: DatasetDescription;
	mimeType?: string;
}>;
export type ReadContext = {
	values: NotebookValues;
	inspection: NotebookInspection;
	attachments: AttachmentRegistry;
	baseUrl: string;
	signal: AbortSignal;
	/** Markup of everything that one evaluated cell displays. */
	displayHtml(cell: number): Promise<string | undefined>;
};

export async function readNotebook(
	selector: ReadSelector,
	options: ReadOptions,
	context: ReadContext,
): Promise<NotebookRead> {
	const signal = options.signal ? AbortSignal.any([options.signal, context.signal]) : context.signal;
	signal.throwIfAborted();
	if (
		(options.format === "bytes" || options.format === "html" || (!isString(selector) && "attachment" in selector)) &&
		(options.columns !== undefined || (options.offset ?? 0) !== 0 || options.limit !== undefined)
	) {
		throw new Error("Byte and HTML reads do not accept dataset projection or row ranges");
	}
	if (!isString(selector) && "attachment" in selector) {
		if (options.format !== undefined && options.format !== "bytes") {
			throw new Error("Attachment reads use format bytes");
		}
		const name = attachmentName(selector.attachment);
		if (!knowsFile(context.inspection, name)) {
			throw new Error("Unknown notebook attachment");
		}
		const file = createFileAttachment(context.baseUrl, context.attachments)(name);
		const response = await fetch(file.href, { signal });
		if (!response.ok) {
			throw new Error(`Unable to read attachment ${name}: HTTP ${response.status}`);
		}
		const data = new Uint8Array(await response.arrayBuffer());
		signal.throwIfAborted();
		return Object.freeze({
			cell: null,
			name,
			revision: 0,
			format: "bytes",
			data,
			mimeType: file.mimeType || "application/octet-stream",
		});
	}
	if (options.format === "html") {
		return readDisplay(selector, context, signal);
	}
	const revision =
		options.revision ??
		(!isString(selector) && "revision" in selector && isNumber(selector.revision) ? selector.revision : undefined);
	if (revision !== undefined && (!Number.isSafeInteger(revision) || revision < 0)) {
		throw new Error("Read revision must be a nonnegative safe integer");
	}
	const entry = await context.values.wait(selector, signal, revision);
	const path = isString(selector) ? [] : (selector.path ?? []);
	const value = await readPath(entry.value, path);
	const format = options.format ?? "native";
	let data = value;
	let dataset: DatasetDescription | undefined;
	if (format === "native" && options.columns === undefined && isArray(value) && !describeDataset(value)) {
		const offset = options.offset ?? 0;
		data = value.slice(offset, options.limit === undefined ? undefined : offset + options.limit);
	} else if (
		format === "arrow" ||
		format === "rows" ||
		options.columns !== undefined ||
		(options.offset ?? 0) !== 0 ||
		options.limit !== undefined
	) {
		const result = await readDataset(value, {
			...options,
			format: format === "bytes" ? "native" : format,
		});
		data = result.data;
		dataset = result.description;
	} else {
		dataset = describeDataset(value) ?? undefined;
		if (format === "bytes") {
			if (value instanceof ArrayBuffer) {
				data = new Uint8Array(value);
			} else if (ArrayBuffer.isView(value)) {
				data = new Uint8Array(value.buffer, value.byteOffset, value.byteLength);
			} else {
				throw new Error("Byte reads require an ArrayBuffer or typed array");
			}
		}
	}
	signal.throwIfAborted();
	if (context.values.entry(selector).revision !== entry.revision) {
		throw new StaleValueError("The value changed during the read");
	}
	return Object.freeze({
		cell: entry.cell,
		name: entry.name,
		revision: entry.revision,
		format,
		data,
		dataset,
		mimeType: format === "arrow" ? "application/vnd.apache.arrow.stream" : undefined,
	});
}

async function readDisplay(selector: ValueSelector, context: ReadContext, signal: AbortSignal): Promise<NotebookRead> {
	const cell = isString(selector) ? undefined : selector.cell;
	if (cell === undefined) {
		throw new TypeError("HTML reads select a cell");
	}
	const revision = await context.values.waitCell(cell, signal);
	const data = await context.displayHtml(cell);
	signal.throwIfAborted();
	if (data === undefined) {
		throw new Error("Cell is outside the evaluated selection");
	}
	return Object.freeze({ cell, name: null, revision, format: "html", data, mimeType: "text/html" });
}

async function readPath(value: RuntimeValue, path: ReadonlyArray<string | number>): Promise<RuntimeValue> {
	const [key, ...rest] = path;
	if (key === undefined) {
		return value;
	}
	if (!isString(key) && (!isNumber(key) || !Number.isSafeInteger(key) || key < 0)) {
		throw new TypeError("Value paths contain property names or nonnegative indexes");
	}
	return readPath(await readKey(value, key), rest);
}

async function readKey(value: RuntimeValue, key: string | number): Promise<RuntimeValue> {
	const label = JSON.stringify(key);
	if (!isObjectValue(value)) {
		throw new TypeError(`Cannot read ${label} from a ${javaScriptKind(value)}`);
	}
	if (value instanceof Map && value.has(key)) {
		return runtimeValue(value.get(key));
	}
	const property = ownProperty(value, key);
	if (property) {
		if (!("value" in property)) {
			throw new TypeError(`Property ${label} is computed by a getter`);
		}
		return property.value;
	}
	const rows = isArray(value) ? undefined : describeDataset(value);
	if (isString(key)) {
		if (rows || isArray(value)) {
			throw new RangeError(`${label} is not a property of this value. Select it as a column to read it from every row`);
		}
		const names = (value instanceof Map ? [...value.keys()] : Object.keys(value)).slice(0, 10).map(String);
		throw new RangeError(`No property ${label}. This value has ${names.length ? names.join(", ") : "no properties"}`);
	}
	const count = isArray(value) ? value.length : rows?.rowCount;
	if (count === undefined) {
		throw new RangeError(`No property ${label}`);
	}
	if (key >= count) {
		throw new RangeError(`Index ${label} is outside the ${count} items of this value`);
	}
	if (!rows) {
		return undefined;
	}
	const { data } = await readDataset(value, { format: "rows", offset: key, limit: 1 });
	return isArray(data) ? data[0] : undefined;
}

/** Whether the notebook provides a file or one of its cells opens it. */
function knowsFile({ attachments, cells }: NotebookInspection, name: string): boolean {
	return Object.hasOwn(attachments, name) || cells.some(({ files }) => files.includes(name));
}
