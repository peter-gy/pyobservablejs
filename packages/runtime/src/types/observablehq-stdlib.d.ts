declare module "@observablehq/stdlib" {
	import type { RuntimeValue } from "@observablehq/runtime";

	type SQLiteValue = null | boolean | number | string | Uint8Array;
	type SQLiteRows = Array<Record<string, SQLiteValue>> & { columns?: Array<string> };
	type SQLiteSource = string | ArrayBuffer | Uint8Array | { arrayBuffer(): Promise<ArrayBuffer> };
	interface SQLiteDatabase {
		exec(
			query: string,
			params?: Array<SQLiteValue>,
		): Array<{ columns: Array<string>; values: Array<Array<SQLiteValue>> }>;
	}
	interface SQLiteClient {
		readonly dialect: "sqlite";
		query(query: string, params?: Array<SQLiteValue>): Promise<SQLiteRows>;
		queryRow(query: string, params?: Array<SQLiteValue>): Promise<SQLiteRows[number] | null>;
		sql(strings: ReadonlyArray<string>, ...params: Array<SQLiteValue>): Promise<SQLiteRows>;
		queryTag(strings: ReadonlyArray<string>, ...params: Array<SQLiteValue>): [string, Array<SQLiteValue>];
		describeTables(options?: { schema?: string }): Promise<SQLiteRows>;
		describeColumns(options: { schema?: string; table: string }): Promise<SQLiteRows>;
		describe(table?: string): Promise<HTMLTableElement & { value: SQLiteRows }>;
		explain(query: string, params?: Array<SQLiteValue>): Promise<HTMLPreElement>;
	}
	interface SQLiteClientConstructor {
		new (database: SQLiteDatabase): SQLiteClient;
		open(source: SQLiteSource): Promise<SQLiteClient>;
	}
	export interface MutableValue {
		value: RuntimeValue;
		generator: Generator<RuntimeValue>;
	}
	interface MutableConstructor {
		new (value: RuntimeValue): MutableValue;
	}
	interface DuckDBClientConstructor {
		of(
			sources?: Record<string, RuntimeValue>,
			config?: { query?: Record<string, RuntimeValue>; [name: string]: RuntimeValue },
		): Promise<RuntimeValue>;
	}
	/** Applies the operations or the SQL of a data cell to any kind of source. */
	export interface QueryHelper {
		(source: RuntimeValue, ...rest: Array<RuntimeValue>): Promise<RuntimeValue>;
		sql(
			source: RuntimeValue,
			...rest: Array<RuntimeValue>
		): (strings: ReadonlyArray<string>, ...parameters: Array<RuntimeValue>) => Promise<RuntimeValue>;
	}
	class FileAttachment {
		readonly name: string;
		readonly mimeType?: string;
		constructor(url: string | Promise<string>, name: string, mimeType?: string);
		url(): Promise<string>;
		blob(): Promise<Blob>;
		arrayBuffer(): Promise<ArrayBuffer>;
	}
	interface FileAttachmentFactory {
		(name: string): FileAttachment;
		prototype: FileAttachment & { constructor: typeof FileAttachment };
	}
	export function FileAttachments(resolve: (name: string) => string | null): FileAttachmentFactory;
	export class Library {
		Mutable(): MutableConstructor;
		static require: (...specifiers: Array<string>) => Promise<RuntimeValue>;
		constructor(resolver?: (specifier: string, base?: string) => string | Promise<string>);
		SQLiteDatabaseClient(): SQLiteClientConstructor;
		DuckDBClient(): DuckDBClientConstructor;
		__query(): QueryHelper;
		[name: string]: RuntimeValue;
	}
}
