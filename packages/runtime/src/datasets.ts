import type { DataType, Field, Schema } from "apache-arrow";
import type { BigIntArray, TypedArray } from "apache-arrow/interfaces";
import {
	isArrowDataset,
	isNativeField,
	arrowBytes,
	apacheTable,
	arrowSchema,
	dataProperty,
	propertyDescriptor,
	dataArray,
	loadArrow,
} from "./arrow";
import type { ArrowModule, NativeField } from "./arrow";
import {
	isArray,
	isBigInt,
	isBoolean,
	isCallable,
	isNumber,
	isObjectValue,
	isString,
	javaScriptKind,
} from "./value-kind";
import { isReactElement } from "./react-element";
import { ownKeys, ownProperty, prototypeOf, runtimeValue } from "./values";
import type { RuntimeValue } from "./values";

export type ColumnInfo = Readonly<{ name: string; type: string; nullable: boolean | null }>;
export type DatasetDescription = Readonly<{
	kind: "arrow" | "arquero" | "rows" | "array";
	rowCount: number;
	columns: ReadonlyArray<ColumnInfo>;
	schemaSource: "native" | "sampled";
	sampledRows: number;
}>;
export type DatasetReadOptions = {
	format: "native" | "rows" | "arrow";
	columns?: ReadonlyArray<string>;
	offset?: number;
	limit?: number;
};
export type DatasetRead = {
	data: RuntimeValue | Uint8Array;
	description: DatasetDescription;
	format: DatasetReadOptions["format"];
};

interface ArqueroDataset {
	numRows(): number;
	columnNames(): Array<string>;
	objects(options?: { limit?: number; offset?: number; columns?: Array<string> }): Array<object>;
	select(...columns: Array<string>): ArqueroDataset;
	ungroup(): ArqueroDataset;
	slice(start: number, end: number): ArqueroDataset;
	toArrowIPC?(): Uint8Array;
	toArrowBuffer?(): ArrayBuffer | Uint8Array;
}
type Row = Record<string, RuntimeValue>;
type TypeFormatter = (this: RuntimeValue) => RuntimeValue;
type NumericArray = TypedArray | BigIntArray;
const NUMERIC_ARRAYS = {
	Int8Array: { constructor: Int8Array, type: "Int8" },
	Int16Array: { constructor: Int16Array, type: "Int16" },
	Int32Array: { constructor: Int32Array, type: "Int32" },
	Uint8Array: { constructor: Uint8Array, type: "Uint8" },
	Uint8ClampedArray: { constructor: Uint8ClampedArray, type: "Uint8" },
	Uint16Array: { constructor: Uint16Array, type: "Uint16" },
	Uint32Array: { constructor: Uint32Array, type: "Uint32" },
	Float32Array: { constructor: Float32Array, type: "Float32" },
	Float64Array: { constructor: Float64Array, type: "Float64" },
	BigInt64Array: { constructor: BigInt64Array, type: "Int64" },
	BigUint64Array: { constructor: BigUint64Array, type: "Uint64" },
} as const;
const SAMPLE_ROWS = 100;
const typedArrayPrototype = prototypeOf(Uint8Array.prototype) ?? Uint8Array.prototype;
const typedArrayName = ownProperty(typedArrayPrototype, Symbol.toStringTag)?.get;
const typedArrayLength = ownProperty(typedArrayPrototype, "length")?.get;

export function describeDataset(value: RuntimeValue): DatasetDescription | null {
	try {
		return describeValue(value);
	} catch {
		return null;
	}
}

function describeValue(value: RuntimeValue): DatasetDescription | null {
	if (isArrowDataset(value)) {
		const fields = dataArray(dataProperty(dataProperty(value, "schema"), "fields"));
		if (!fields?.every(isNativeField)) {
			return null;
		}
		return description("arrow", value.numRows, nativeColumns(fields), "native", 0);
	}
	if (isArqueroDataset(value)) {
		const sample = value.objects({ limit: SAMPLE_ROWS });
		return description("arquero", value.numRows(), inferColumns(sample, value.columnNames()), "sampled", sample.length);
	}
	if (isNumericArray(value)) {
		const { type } = numericArrayKind(value);
		const length = runtimeValue(typedArrayLength?.call(value));
		if (!isNumber(length)) {
			return null;
		}
		return description("array", length, [{ name: "value", type, nullable: false }], "native", 0);
	}
	if (!isArray(value)) {
		return null;
	}
	const length = dataProperty(value, "length");
	if (!isNumber(length)) {
		return null;
	}
	const sample = dataArray(value, SAMPLE_ROWS);
	if (!sample) {
		return null;
	}
	const schema = arraySchema(value, sample);
	// An empty array has no rows to infer columns from.
	if (length === 0 && !schema) {
		return description("rows", 0, [], "sampled", 0);
	}
	if (schema || sample.every(isRow)) {
		const added = schema
			? inferColumns(
					sample,
					rowNames(sample).filter((name) => !schema.some((field) => field.name === name)),
				)
			: [];
		const native = schema !== null && added.length === 0;
		return description(
			"rows",
			length,
			schema ? [...schema, ...added] : inferColumns(sample),
			native ? "native" : "sampled",
			native ? 0 : sample.length,
		);
	}
	if (sample.some((item) => !isScalar(item))) {
		return null;
	}
	return description("array", length, [inferColumn("value", sample)], "sampled", sample.length);
}

export async function readDataset(value: RuntimeValue, options: DatasetReadOptions): Promise<DatasetRead> {
	if (!["native", "rows", "arrow"].includes(options.format)) {
		throw new TypeError(`Unsupported dataset format: ${options.format}`);
	}
	const initial = describeDataset(value);
	if (!initial) {
		throw new TypeError(
			`${notDataset(value)}. Datasets are Arrow or Arquero tables, typed arrays, and arrays of objects or scalars`,
		);
	}
	const offset = nonnegativeIndex(options.offset ?? 0, "offset");
	const limit = options.limit === undefined ? undefined : nonnegativeIndex(options.limit, "limit");
	const end = limit === undefined ? initial.rowCount : Math.min(initial.rowCount, offset + limit);
	const unchanged = options.columns === undefined && offset === 0 && limit === undefined;
	if (options.format === "native" && unchanged) {
		return { data: value, description: initial, format: "native" };
	}
	const selectedRows = isArray(value) ? value.slice(offset, end) : [];
	if (initial.kind === "rows" && selectedRows.some((row) => !isRow(row))) {
		throw new TypeError("Row datasets must contain objects");
	}
	if (initial.kind === "rows" && (options.format !== "native" || options.columns)) {
		validateRowProperties(selectedRows, options.columns);
	}
	const available =
		initial.rowCount === 0 && !initial.columns.length && options.columns
			? options.columns.map((name) => ({ name, type: "unknown", nullable: null }))
			: initial.kind === "rows"
				? rowColumns(selectedRows, initial, options.columns)
				: initial.columns;
	const columns = options.columns ? [...options.columns] : available.map((column) => column.name);
	if (options.columns && columns.length === 0) {
		throw new TypeError("columns must contain at least one column name");
	}
	if (
		new Set(columns).size !== columns.length &&
		(options.columns || options.format === "rows" || initial.kind === "rows")
	) {
		throw new TypeError("Row projections require unique column names");
	}
	for (const column of columns) {
		if (!available.some(({ name }) => name === column)) {
			throw new RangeError(`Unknown dataset column: ${column}`);
		}
	}
	const rowCount = Math.max(0, end - Math.min(offset, initial.rowCount));
	const projected = Object.freeze({
		...initial,
		rowCount,
		columns: Object.freeze(
			(options.columns
				? columns.flatMap((name) => available.find((column) => column.name === name) ?? [])
				: available
			).map((column) => Object.freeze({ ...column })),
		),
	});
	if (isNumericArray(value)) {
		const selected = offset === 0 && limit === undefined ? value : value.subarray(offset, end);
		if (options.format === "native") {
			return { data: selected, description: projected, format: "native" };
		}
		if (options.format === "rows") {
			return {
				data: Array.from<number | bigint, Row>(selected, (value) => ({ value })),
				description: projected,
				format: "rows",
			};
		}
		const arrow = await loadArrow();
		const { constructor } = numericArrayKind(selected);
		// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- Typed arrays also accept SharedArrayBuffer storage.
		const native = new constructor(selected.buffer as ArrayBuffer, selected.byteOffset, selected.length);
		return {
			data: arrow.tableToIPC(arrow.tableFromArrays({ value: native })),
			description: projected,
			format: "arrow",
		};
	}
	if (isArrowDataset(value)) {
		let table = options.columns ? value.select(columns) : value;
		if (offset !== 0 || limit !== undefined) {
			table = (await apacheTable(table)).slice(offset, end);
		}
		if (options.format === "native") {
			return { data: table, description: projected, format: "native" };
		}
		if (options.format === "arrow") {
			return { data: await arrowBytes(table), description: projected, format: "arrow" };
		}
		const vectors = columns.map((name) => table.getChild(name));
		const rows = Array.from({ length: table.numRows }, (_, index) =>
			Object.fromEntries(columns.map((name, column) => [name, vectors[column]?.get(index)])),
		);
		return { data: rows, description: projected, format: "rows" };
	}
	if (isArqueroDataset(value)) {
		let table = options.columns ? value.select(...columns) : value;
		if (offset !== 0 || limit !== undefined) {
			table = table.ungroup().slice(offset, end);
		}
		if (options.format === "native") {
			return { data: table, description: projected, format: "native" };
		}
		if (options.format === "arrow") {
			const bytes = table.toArrowIPC?.() ?? table.toArrowBuffer?.();
			if (!bytes) {
				throw new TypeError("Arquero dataset does not provide Arrow IPC export");
			}
			return {
				data: bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes),
				description: projected,
				format: "arrow",
			};
		}
		return { data: table.objects().map((row) => selectRow(row, columns)), description: projected, format: "rows" };
	}
	if (!isArray(value)) {
		throw new TypeError(notDataset(value));
	}
	const sliced = selectedRows;
	if (options.format === "arrow") {
		// Capture projected values before yielding to the lazy Arrow import, without rebuilding rows.
		const read = (row: RuntimeValue, column: ColumnInfo) =>
			initial.kind === "array" ? row : ownValue(row, column.name);
		const columnValues = projected.columns.map((column) => sliced.map((row) => read(row, column) ?? null));
		// A range of rows keeps the number type of the whole column.
		const fractional = projected.columns.map(
			(column) => sliced.length < value.length && value.some((row) => isFractional(read(row, column))),
		);
		validateNestedValues(columnValues);
		const arrow = await loadArrow();
		const sourceSchema = nativeArraySchema(value);
		const nativeSchema = sourceSchema ? await arrowSchema(sourceSchema) : undefined;
		const nativeFields: ReadonlyArray<Field<DataType>> | undefined = nativeSchema?.fields;
		const vectors = Object.fromEntries(
			projected.columns.map((column, index) => {
				const values = columnValues[index];
				const type: DataType =
					nativeFields?.find((field) => field.name === column.name)?.type ??
					(values.some((entry) => entry !== null && entry !== undefined)
						? fractional[index]
							? new arrow.Float64()
							: columnType(values, arrow)
						: emptyColumnType(column.type, arrow));
				// Missing nested properties are nulls, including list and struct children.
				const builder = arrow.makeBuilder({ type, nullValues: [null, undefined] });
				const convert = nativeSchema ? undefined : integerConverter(type, arrow);
				for (const value of values) {
					builder.append(convert ? convert(value) : value);
				}
				return [column.name, builder.finish().toVector()];
			}),
		);
		const table = projected.columns.length ? new arrow.Table(vectors) : columnlessTable(sliced.length, arrow);
		const schema = new arrow.Schema(
			table.schema.fields.map(
				(field, index) =>
					nativeSchema?.fields.find((item) => item.name === field.name) ??
					field.clone({
						nullable: projected.columns[index]?.nullable ?? field.nullable,
					}),
			),
			nativeSchema?.metadata,
		);
		const typed = new arrow.Table(
			schema,
			table.batches.map((batch) => new arrow.RecordBatch(schema, batch.data)),
		);
		return { data: await arrowBytes(typed), description: projected, format: "arrow" };
	}
	const data =
		options.format === "native" && options.columns === undefined
			? sliced
			: sliced.map((row) => (initial.kind === "array" ? { value: row } : selectRow(row, columns)));
	return { data, description: projected, format: options.format };
}

/** Rows without properties still have a count. */
function columnlessTable(length: number, arrow: ArrowModule) {
	const data = arrow.makeData({ type: new arrow.Struct([]), length, children: [], nullCount: 0 });
	return new arrow.Table(new arrow.RecordBatch(new arrow.Schema([]), data));
}

function numericArrayName(value: RuntimeValue): keyof typeof NUMERIC_ARRAYS | null {
	if (!ArrayBuffer.isView(value)) {
		return null;
	}
	const name = runtimeValue(typedArrayName?.call(value));
	return isString(name) && isNumericArrayName(name) ? name : null;
}

function numericArrayKind(value: NumericArray) {
	const name = numericArrayName(value);
	if (!name) {
		throw new TypeError("Unsupported typed array");
	}
	return NUMERIC_ARRAYS[name];
}

function isNumericArrayName(name: string): name is keyof typeof NUMERIC_ARRAYS {
	return Object.hasOwn(NUMERIC_ARRAYS, name);
}

function isNumericArray(value: RuntimeValue): value is NumericArray {
	return numericArrayName(value) !== null;
}

function description(
	kind: DatasetDescription["kind"],
	rowCount: number,
	columns: Array<ColumnInfo>,
	schemaSource: DatasetDescription["schemaSource"],
	sampledRows: number,
): DatasetDescription {
	if (!Number.isSafeInteger(rowCount) || rowCount < 0) {
		throw new TypeError("Dataset row count must be a nonnegative safe integer");
	}
	return Object.freeze({
		kind,
		rowCount,
		columns: Object.freeze(columns.map((column) => Object.freeze(column))),
		schemaSource,
		sampledRows,
	});
}

function isArqueroDataset(value: RuntimeValue): value is RuntimeValue & ArqueroDataset {
	return (
		isObjectValue(value) &&
		["numRows", "columnNames", "objects", "select", "ungroup", "slice"].every((name) =>
			isCallable(dataProperty(value, name)),
		)
	);
}

function nativeColumns(fields: ReadonlyArray<NativeField>): Array<ColumnInfo> {
	return fields.map((field) => {
		const name = dataProperty(field, "name");
		if (!isString(name)) {
			throw new TypeError("Dataset column name must be a string");
		}
		const nullable = dataProperty(field, "nullable");
		return { name, type: nativeTypeName(dataProperty(field, "type")), nullable: isBoolean(nullable) ? nullable : null };
	});
}

function nativeTypeName(type: RuntimeValue): string {
	if (isString(type)) {
		return type;
	}
	if (!hasDataProperties(type)) {
		return "unknown";
	}
	const format = dataProperty(type, "toString");
	if (isCallable(format) && format !== Object.prototype.toString) {
		// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The result is checked before use.
		const text = (format as TypeFormatter).call(type);
		if (isString(text)) {
			return text;
		}
	}
	return JSON.stringify(type) ?? "unknown";
}

function arraySchema(value: Array<RuntimeValue>, sample: ReadonlyArray<RuntimeValue>): Array<ColumnInfo> | null {
	const schema = ownProperty(value, "schema")?.value;
	const fields = dataArray(schema) ?? dataArray(dataProperty(schema, "fields"));
	if (fields?.every(isNativeField)) {
		// A join can repeat a column that the rows hold once.
		return [...new Map(nativeColumns(fields).map((column) => [column.name, column])).values()];
	}
	// CSV headers describe the input, not rows subsequently replaced or extended.
	// Nonempty arrays use their actual fields; empty files retain their headers.
	if (sample.length) {
		return null;
	}
	const names = dataArray(ownProperty(value, "columns")?.value);
	if (names?.every(isString)) {
		return names.map((name) => ({ name, type: "unknown", nullable: null }));
	}
	return null;
}

function nativeArraySchema(value: Array<RuntimeValue>): Schema | null {
	const schema = ownProperty(value, "schema")?.value;
	const fields = dataArray(dataProperty(schema, "fields"));
	if (
		isObjectValue(schema) &&
		fields?.every((field) => isNativeField(field) && isNumber(dataProperty(dataProperty(field, "type"), "typeId"))) &&
		hasDataProperties(schema)
	) {
		// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The fields carry Arrow type ids, and arrowSchema rebuilds them.
		return schema as Schema;
	}
	return null;
}

function isRow(value: RuntimeValue): value is Row {
	return isObjectValue(value) && (dataTag(value) === "[object Object]" || isArrowRow(value));
}

function isArrowRow(value: RuntimeValue): value is Row {
	return isObjectValue(value) && dataTag(value) === "[object Row]";
}

function dataTag(value: RuntimeValue): string | null {
	const tag = propertyDescriptor(value, Symbol.toStringTag);
	return tag && !("value" in tag) ? null : Object.prototype.toString.call(value);
}

function hasDataProperties(value: RuntimeValue, seen = new WeakSet<object>(), depth = 0): boolean {
	if (isCallable(value)) {
		return false;
	}
	if (!isObjectValue(value)) {
		return true;
	}
	const formatter = propertyDescriptor(value, "toString");
	if (formatter && !("value" in formatter)) {
		return false;
	}
	if (depth > 30 || propertyDescriptor(value, "toJSON")) {
		return false;
	}
	if (seen.has(value)) {
		return true;
	}
	seen.add(value);
	return Reflect.ownKeys(value).every((key) => {
		const descriptor = ownProperty(value, key);
		return (
			!!descriptor &&
			"value" in descriptor &&
			(!descriptor.enumerable || hasDataProperties(descriptor.value, seen, depth + 1))
		);
	});
}

function isScalar(value: RuntimeValue): boolean {
	return value === null || value === undefined || !isObjectValue(value) || value instanceof Date;
}

function inferColumns(rows: ReadonlyArray<RuntimeValue>, names?: ReadonlyArray<string>): Array<ColumnInfo> {
	const columns = names ?? rowNames(rows);
	return columns.map((name) =>
		inferColumn(
			name,
			rows.map((row) => ownValue(row, name)),
		),
	);
}

function rowColumns(
	rows: ReadonlyArray<RuntimeValue>,
	initial: DatasetDescription,
	selected?: ReadonlyArray<string>,
): ReadonlyArray<ColumnInfo> {
	const declared = new Map(initial.columns.map((column) => [column.name, column]));
	const names = new Set(declared.keys());
	if (!selected?.every((name) => declared.has(name))) {
		for (const name of rowNames(rows)) {
			names.add(name);
		}
	}
	return inferColumns(rows.slice(0, SAMPLE_ROWS), [...names]).map((column) => {
		const previous = declared.get(column.name);
		if (previous && initial.schemaSource === "native") {
			return previous;
		}
		return previous && column.type === "unknown"
			? { name: column.name, type: previous.type, nullable: column.nullable }
			: column;
	});
}

function rowNames(rows: ReadonlyArray<RuntimeValue>): Array<string> {
	const names = new Set<string>();
	for (const row of rows) {
		if (!isRow(row)) {
			continue;
		}
		const arrow = isArrowRow(row);
		for (const name of ownKeys(row)) {
			if (names.has(name)) {
				continue;
			}
			const descriptor = ownProperty(row, name);
			if (arrow || (descriptor && "value" in descriptor)) {
				names.add(name);
			}
		}
	}
	return [...names];
}

function inferColumn(name: string, values: ReadonlyArray<RuntimeValue>): ColumnInfo {
	const types = new Set<string>();
	for (const value of values) {
		if (value !== null && value !== undefined) {
			types.add(value instanceof Date ? "date" : javaScriptKind(value));
		}
	}
	return {
		name,
		type: types.size > 1 ? "mixed" : (types.values().next().value ?? "unknown"),
		nullable: values.length ? values.some((value) => value === null || value === undefined) : null,
	};
}

function ownValue(value: RuntimeValue, name: string): RuntimeValue {
	if (!isObjectValue(value)) {
		return undefined;
	}
	const property = ownProperty(value, name);
	if (!property) {
		return undefined;
	}
	if (property.value !== undefined) {
		return property.value;
	}
	// Arrow rows expose their schema fields through a native Proxy.
	return isArrowRow(value) ? value[name] : undefined;
}

function selectRow(row: RuntimeValue, columns: ReadonlyArray<string>): Row {
	return Object.fromEntries(columns.map((name) => [name, ownValue(row, name)]));
}

function validateRowProperties(rows: ReadonlyArray<RuntimeValue>, columns?: ReadonlyArray<string>): void {
	for (const row of rows) {
		if (!isObjectValue(row)) {
			continue;
		}
		for (const key of columns ?? ownKeys(row)) {
			const descriptor = ownProperty(row, key);
			if (!descriptor || (!descriptor.enumerable && !columns)) {
				continue;
			}
			if ("get" in descriptor || "set" in descriptor) {
				throw new TypeError(`Dataset row property ${key} is an accessor`);
			}
		}
	}
}

function validateNestedValues(columns: ReadonlyArray<ReadonlyArray<RuntimeValue>>): void {
	const ancestors = new WeakSet<object>();
	const validated = new WeakSet<object>();
	function visit(value: RuntimeValue, depth: number): void {
		if (depth > 30) {
			throw new TypeError("Dataset nesting exceeds the Arrow conversion limit");
		}
		if (!isObjectValue(value) || value instanceof Date) {
			return;
		}
		if (ancestors.has(value)) {
			throw new TypeError("Cyclic values cannot be exported as Arrow");
		}
		if (validated.has(value)) {
			return;
		}
		ancestors.add(value);
		if (isArray(value)) {
			const children = dataArray(value);
			if (!children) {
				throw new TypeError("Dataset list values must have data properties");
			}
			for (const child of children) {
				visit(child, depth + 1);
			}
		} else if (isRow(value)) {
			validateRowProperties([value]);
			for (const name of ownKeys(value)) {
				visit(ownValue(value, name), depth + 1);
			}
		}
		ancestors.delete(value);
		validated.add(value);
	}
	// Schema inference merges sibling rows; cycle detection must follow each
	// value's own ancestry, so shared but acyclic nested records remain valid.
	for (const column of columns) {
		for (const value of column) {
			visit(value, 0);
		}
	}
}

function columnType(values: ReadonlyArray<RuntimeValue>, arrow: ArrowModule, depth = 0): DataType {
	if (depth > 30) {
		throw new TypeError("Dataset nesting exceeds the Arrow conversion limit");
	}
	const valid = values.filter((value) => value !== null && value !== undefined);
	if (!valid.length) {
		return new arrow.Null();
	}
	if (valid.every(isNumber)) {
		return valid.some(isFractional) ? new arrow.Float64() : new arrow.Int64();
	}
	if (valid.every(isString)) {
		return new arrow.Utf8();
	}
	if (valid.every(isBoolean)) {
		return new arrow.Bool();
	}
	if (valid.every(isBigInt)) {
		return integerType(valid, arrow);
	}
	if (valid.every((value) => value instanceof Date)) {
		return new arrow.TimestampMillisecond();
	}
	if (valid.every(isArray)) {
		const children = valid.flatMap((value) => {
			const items = dataArray(value);
			if (!items) {
				throw new TypeError("Dataset list values must have data properties");
			}
			return items;
		});
		return new arrow.List(new arrow.Field("item", columnType(children, arrow, depth + 1), true));
	}
	if (valid.every(isRow)) {
		validateRowProperties(valid);
		return new arrow.Struct(
			rowNames(valid).map(
				(name) =>
					new arrow.Field(
						name,
						columnType(
							valid.map((row) => ownValue(row, name)),
							arrow,
							depth + 1,
						),
						true,
					),
			),
		);
	}
	throw new TypeError("Dataset columns contain mixed or unsupported JavaScript types");
}

/** A number that a 64-bit integer cannot hold exactly. */
function isFractional(value: RuntimeValue): boolean {
	return isNumber(value) && (!Number.isSafeInteger(value) || Object.is(value, -0));
}

function childFields(type: DataType): ReadonlyArray<Field<DataType>> {
	return type.children;
}

/** Arrow writes 64-bit integers from BigInt values, at any depth of a column. */
function integerConverter(type: DataType, arrow: ArrowModule): ((value: RuntimeValue) => RuntimeValue) | undefined {
	if (arrow.DataType.isInt(type) && type.bitWidth === 64) {
		return (value) => (isNumber(value) ? BigInt(value) : value);
	}
	if (arrow.DataType.isList(type)) {
		const convert = integerConverter(childFields(type)[0].type, arrow);
		return convert && ((value) => (isArray(value) ? value.map(convert) : value));
	}
	if (!arrow.DataType.isStruct(type)) {
		return undefined;
	}
	const converters = childFields(type).map((field) => [field.name, integerConverter(field.type, arrow)] as const);
	if (!converters.some(([, convert]) => convert)) {
		return undefined;
	}
	return (value) =>
		isObjectValue(value)
			? Object.fromEntries(
					converters.map(([name, convert]) => {
						const child = ownValue(value, name);
						return [name, convert ? convert(child) : child];
					}),
				)
			: value;
}

function notDataset(value: RuntimeValue): string {
	if (isReactElement(value) || value instanceof Element) {
		return "This value is a rendered element";
	}
	return isArray(value)
		? "The items of this array have no common shape"
		: `This ${javaScriptKind(value)} is not a dataset`;
}

function integerType(integers: ReadonlyArray<bigint>, arrow: ArrowModule) {
	const signed = integers.every((value) => value >= -(1n << 63n) && value < 1n << 63n);
	if (signed) {
		return new arrow.Int64();
	}
	if (integers.every((value) => value >= 0n && value < 1n << 64n)) {
		return new arrow.Uint64();
	}
	throw new RangeError("BigInt values exceed the range of an Arrow 64-bit integer column");
}

function nonnegativeIndex(value: number, name: string): number {
	if (!Number.isSafeInteger(value) || value < 0) {
		throw new RangeError(`${name} must be a nonnegative safe integer`);
	}
	return value;
}

function emptyColumnType(type: string, arrow: ArrowModule) {
	switch (type.toLowerCase()) {
		case "string":
			return new arrow.Utf8();
		case "number":
		case "integer":
			return new arrow.Float64();
		case "boolean":
			return new arrow.Bool();
		case "bigint":
			return new arrow.Int64();
		case "date":
		case "datetime":
			return new arrow.TimestampMillisecond();
		default:
			return new arrow.Null();
	}
}
