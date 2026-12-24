import { FileAttachment, library, runtime as kitRuntime } from "@observablehq/notebook-kit/runtime";
import type { NotebookRuntime } from "@observablehq/notebook-kit/runtime";
import type { RuntimeValue } from "@observablehq/runtime";
import { Library } from "@observablehq/stdlib";
import { attachmentName } from "./attachment-info";
import type { AttachmentInfo } from "./attachment-info";
import { isCallable, isObjectValue, isString } from "./value-kind";

export type AttachmentRegistry = {
	files: ReadonlyMap<string, NotebookFile>;
	blobUrls: Map<string, string>;
	disposed: boolean;
	cleanup(): void;
};

const blobUrlPromises = new WeakMap<AttachmentRegistry, Map<string, Promise<string>>>();

type NotebookFile = ReturnType<typeof FileAttachment>;
type FileAttachmentFactory = {
	(name: string, base?: string): NotebookFile;
	prototype: typeof FileAttachment.prototype;
};
type FileResolver = Parameters<NotebookRuntime["runtime"]["fileAttachments"]>[0];
type DuckDBFile = Pick<NotebookFile, "name" | "href">;
type DuckDBFileAttachment = {
	name: string;
	href?: string;
	url(): Promise<string>;
	blob(): Promise<Blob>;
};
type RuntimeRecord = Record<string, RuntimeValue>;
type DuckDBMethod<Receiver extends object> = (this: Receiver, ...args: Array<RuntimeValue>) => RuntimeValue;

type SQLiteModule = {
	Database: new (bytes: Uint8Array) => ConstructorParameters<typeof ClassicSQLiteDatabaseClient>[0];
};

const ClassicSQLiteDatabaseClient = new Library().SQLiteDatabaseClient();
export type SQLiteSource = Parameters<typeof ClassicSQLiteDatabaseClient.open>[0];

/**
 * Notebook Kit's sql.js build behind the classic client, which adds `query`,
 * `queryRow`, and the `describe` methods to Notebook Kit's `sql`.
 */
export class SQLiteDatabaseClient extends ClassicSQLiteDatabaseClient {
	static async open(source: SQLiteSource | Promise<SQLiteSource>): Promise<SQLiteDatabaseClient> {
		const [SQLite, bytes]: [SQLiteModule, Uint8Array] = await Promise.all([
			// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- Notebook Kit's sql.js build has no types.
			library.SQLite() as Promise<SQLiteModule>,
			Promise.resolve(source).then(sqliteBytes),
		]);
		return new SQLiteDatabaseClient(new SQLite.Database(bytes));
	}
}

async function sqliteBytes(source: SQLiteSource): Promise<Uint8Array> {
	if (isString(source)) {
		return fetch(source).then(sqliteBytes);
	}
	if (source instanceof ArrayBuffer) {
		return new Uint8Array(source);
	}
	if (source instanceof Uint8Array) {
		return source;
	}
	return source.arrayBuffer().then(sqliteBytes);
}

/** Open databases from the attachments that compiled notebook modules declare. */
export function extendRuntimeFileAttachments(runtime: NotebookRuntime, registry: AttachmentRegistry): void {
	const fileAttachments = runtime.runtime.fileAttachments;
	runtime.runtime.fileAttachments = (resolve: FileResolver) => {
		const FileAttachment: FileAttachmentFactory = fileAttachments(resolve);
		const attachment = (name: string) => withDatabases(FileAttachment(name), registry);
		return Object.assign(attachment, { prototype: FileAttachment.prototype });
	};
}

export function createFileAttachment(
	baseUrl: string,
	registry: AttachmentRegistry,
	headless = false,
): FileAttachmentFactory {
	const attachment = (name: string, base?: string) => {
		const key = String(name);
		const registered = base === undefined ? registeredFile(key, registry) : undefined;
		if (headless && !registered && base === undefined && !URL.canParse(key)) {
			throw new Error(`No file is registered as ${JSON.stringify(key)}. Only a displayed page can load it by path`);
		}
		return withDatabases(registered ?? FileAttachment(key, base ?? (baseUrl || document.baseURI)), registry);
	};
	return Object.assign(attachment, { prototype: FileAttachment.prototype });
}

function withDatabases(file: NotebookFile, registry: AttachmentRegistry): NotebookFile {
	return new Proxy(file, {
		get(target, property) {
			if (property === "sqlite") {
				return () => SQLiteDatabaseClient.open(target);
			}
			if (property === "duckdb") {
				return async () => (await loadDuckDBClient(registry)).open(target, undefined);
			}
			return isKeyOf(target, property) ? target[property] : undefined;
		},
	});
}

function registeredFile(name: string, { files }: AttachmentRegistry): NotebookFile | undefined {
	const decoded = safeDecodeURI(name);
	return files.get(attachmentName(name)) ?? (decoded === null ? undefined : files.get(attachmentName(decoded)));
}

export async function loadDuckDBClient(registry: AttachmentRegistry) {
	if (!("Worker" in globalThis)) {
		throw new Error("DuckDB runs in a Web Worker. Evaluate this notebook in a browser or headless Chromium.");
	}
	return createDuckDBClient(await library.DuckDBClient(), registry);
}

/**
 * DuckDB requests files from its worker. Serve each attachment from a `blob:`
 * URL, so the page fetches the file once and DuckDB reads local bytes.
 */
export function createDuckDBClient<T extends object>(DuckDBClient: T, registry: AttachmentRegistry): T {
	return new Proxy(DuckDBClient, {
		get(target, property) {
			if (!isKeyOf(target, property)) {
				return undefined;
			}
			const value = target[property];
			if (!isCallable(value)) {
				return value;
			}
			if (property === "of" || property === "sql") {
				return (...args: Array<RuntimeValue>) => callDuckDBMethod(value, target, wrapDuckDBArgs(args, registry));
			}
			if (property === "open") {
				return async (file: DuckDBFile, ...rest: Array<RuntimeValue>) =>
					callDuckDBMethod(value, target, [await duckDBFile(file, registry), ...rest]);
			}
			if (property === "from") {
				return async (files: Iterable<DuckDBFile>, ...rest: Array<RuntimeValue>) => {
					const served = await Promise.all(Array.from(files, (file) => duckDBFile(file, registry)));
					return callDuckDBMethod(value, target, [served, ...rest]);
				};
			}
			return value;
		},
	});
}

async function duckDBFile(file: DuckDBFile, registry: AttachmentRegistry): Promise<DuckDBFile> {
	return isFileAttachmentLike(file) ? { name: file.name, href: await registeredBlobUrl(file, registry) } : file;
}

function callDuckDBMethod<Receiver extends object>(
	method: CallableFunction,
	receiver: Receiver,
	args: Array<RuntimeValue>,
): RuntimeValue {
	// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- DuckDB static methods take and return runtime values.
	return (method as DuckDBMethod<Receiver>).apply(receiver, args);
}

function wrapDuckDBArgs(args: Array<RuntimeValue>, registry: AttachmentRegistry): Array<RuntimeValue> {
	if (args.length === 0) {
		return args;
	}
	const [sources, ...rest] = args;
	if (isRuntimeArray(sources)) {
		return [wrapDuckDBSourceEntries(sources, registry), ...rest];
	}
	if (isFileAttachmentLike(sources)) {
		return [{ [attachmentTableName(sources.name)]: withDuckDBAttachmentUrl(sources, registry) }, ...rest];
	}
	return [wrapDuckDBSources(sources, registry), ...rest];
}

function wrapDuckDBSources(sources: RuntimeValue, registry: AttachmentRegistry): RuntimeValue {
	if (!isRuntimeRecord(sources)) {
		return sources;
	}
	return Object.fromEntries(
		Object.entries(sources).map(([name, source]) => [name, wrapDuckDBSource(source, registry)]),
	);
}

function wrapDuckDBSourceEntries(sources: Array<RuntimeValue>, registry: AttachmentRegistry): RuntimeRecord {
	const entries = sources.map((source) => duckDBSourceEntry(source, registry));
	return Object.fromEntries(entries.filter((entry) => entry !== undefined));
}

function duckDBSourceEntry(source: RuntimeValue, registry: AttachmentRegistry): [string, RuntimeValue] | undefined {
	if (isRuntimeArray(source) && isString(source[0]) && source.length >= 2) {
		return [source[0], wrapDuckDBSource(source[1], registry)];
	}
	if (isFileAttachmentLike(source)) {
		return [attachmentTableName(source.name), withDuckDBAttachmentUrl(source, registry)];
	}
	if (isRuntimeRecord(source) && isFileAttachmentLike(source.file)) {
		const name = isString(source.name) && source.name ? source.name : attachmentTableName(source.file.name);
		return [name, wrapDuckDBSource(source, registry)];
	}
	return undefined;
}

function wrapDuckDBSource(source: RuntimeValue, registry: AttachmentRegistry): RuntimeValue {
	if (isFileAttachmentLike(source)) {
		return withDuckDBAttachmentUrl(source, registry);
	}
	if (isRuntimeRecord(source) && isFileAttachmentLike(source.file)) {
		return { ...source, file: withDuckDBAttachmentUrl(source.file, registry) };
	}
	return source;
}

function withDuckDBAttachmentUrl<File extends DuckDBFileAttachment>(file: File, registry: AttachmentRegistry): File {
	return new Proxy(file, {
		get(target, property) {
			if (property === "url") {
				return () => registeredBlobUrl(target, registry);
			}
			if (!isKeyOf(target, property)) {
				return undefined;
			}
			return target[property];
		},
	});
}

function isFileAttachmentLike(value: RuntimeValue): value is DuckDBFileAttachment {
	if (!isRuntimeRecord(value)) {
		return false;
	}
	return isString(value.name) && isCallable(value.url) && isCallable(value.blob);
}

function isRuntimeRecord(value: RuntimeValue): value is RuntimeRecord {
	return isObjectValue(value) && !isCallable(value) && !isRuntimeArray(value);
}

function isRuntimeArray(value: RuntimeValue): value is Array<RuntimeValue> {
	return Array.isArray(value);
}

async function registeredBlobUrl(file: DuckDBFileAttachment, registry: AttachmentRegistry): Promise<string> {
	const cacheKey = attachmentCacheKey(file);
	if (registry.disposed) {
		return file.url();
	}
	const cached = registry.blobUrls.get(cacheKey);
	if (cached) {
		return cached;
	}
	const promises = blobUrlPromiseMap(registry);
	const pending = promises.get(cacheKey);
	if (pending) {
		return pending;
	}
	const next = createRegisteredBlobUrl(file, registry, cacheKey);
	promises.set(cacheKey, next);
	try {
		return await next;
	} finally {
		if (promises.get(cacheKey) === next) {
			promises.delete(cacheKey);
		}
	}
}

function blobUrlPromiseMap(registry: AttachmentRegistry): Map<string, Promise<string>> {
	const existing = blobUrlPromises.get(registry);
	if (existing) {
		return existing;
	}
	const promises = new Map<string, Promise<string>>();
	blobUrlPromises.set(registry, promises);
	return promises;
}

async function createRegisteredBlobUrl(
	file: DuckDBFileAttachment,
	registry: AttachmentRegistry,
	cacheKey: string,
): Promise<string> {
	if (!isCallable(URL.createObjectURL)) {
		return file.url();
	}
	const blob = await file.blob();
	if (registry.disposed) {
		return file.url();
	}
	const url = URL.createObjectURL(blob);
	if (registry.disposed) {
		URL.revokeObjectURL(url);
		return file.url();
	}
	registry.blobUrls.set(cacheKey, url);
	return url;
}

function attachmentCacheKey(file: DuckDBFileAttachment): string {
	return `${file.name}\n${file.href ?? ""}`;
}

function attachmentTableName(name: string): string {
	return name.split(".").slice(0, -1).join(".").replace(/@.+?$/, "") || name;
}

function safeDecodeURI(value: string): string | null {
	try {
		return decodeURI(value);
	} catch {
		return null;
	}
}

/**
 * Create this notebook's attachments. Each registry holds its own files, since
 * Notebook Kit's page-wide registry would share names such as `../rows.csv`
 * between notebooks. Relative URLs resolve against the notebook's base URL.
 */
export function registerAttachments(attachments: Record<string, AttachmentInfo>, baseUrl?: string): AttachmentRegistry {
	const base = baseUrl || document.baseURI;
	const files = new Map<string, NotebookFile>();
	for (const [key, { url, ...info }] of Object.entries(attachments)) {
		const name = attachmentName(key);
		files.set(name, kitRuntime.fileAttachments(() => ({ ...info, href: new URL(url, base).href }))(name));
	}
	const blobUrls = new Map<string, string>();
	return {
		files,
		blobUrls,
		disposed: false,
		cleanup() {
			if (this.disposed) {
				return;
			}
			this.disposed = true;
			for (const url of blobUrls.values()) {
				URL.revokeObjectURL(url);
			}
			blobUrls.clear();
			blobUrlPromises.delete(this);
		},
	};
}

function isKeyOf<Target extends object>(target: Target, property: PropertyKey): property is keyof Target {
	return property in target;
}
