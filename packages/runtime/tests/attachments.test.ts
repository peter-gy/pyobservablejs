import { afterEach, describe, expect, test, vi } from "vite-plus/test";
import { library } from "@observablehq/notebook-kit/runtime";
import type { RuntimeValue } from "@observablehq/runtime";
import {
	createDuckDBClient,
	createFileAttachment,
	registerAttachments,
	SQLiteDatabaseClient,
} from "../src/attachments";
import { createRuntime, createRuntimeCleanup } from "../src/environment";
import type { NotebookOptions } from "../src/environment";
import { isCallable, isObjectValue } from "../src/value-kind";
import { deferred, stubDuckDBClient } from "./testing";

const baseOptions: NotebookOptions = {
	attachments: {},
	baseUrl: "",
	variables: {},
	showSource: false,
};

afterEach(() => {
	vi.restoreAllMocks();
});

test("shares concurrent DuckDB blob URL creation", async () => {
	const createObjectURL = vi.fn().mockReturnValueOnce("blob:first").mockReturnValueOnce("blob:second");
	const revokeObjectURL = vi.fn();
	const originalCreateObjectURL = URL.createObjectURL;
	const originalRevokeObjectURL = URL.revokeObjectURL;
	Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
	Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
	const registry = registerAttachments({});
	const pendingBlob = deferred<Blob>();
	const file = {
		name: "data.csv",
		href: "https://static.example/data.csv",
		url: vi.fn(async () => "https://static.example/data.csv"),
		blob: vi.fn(() => pendingBlob.promise),
	};
	const DuckDBClient = createDuckDBIdentityClient();

	try {
		const sources = createDuckDBClient(DuckDBClient, registry).of({ data: file });
		const first = sources.data.url();
		const second = sources.data.url();
		expect(file.blob).toHaveBeenCalledOnce();

		pendingBlob.resolve(new Blob(["x"], { type: "text/csv" }));
		await expect(Promise.all([first, second])).resolves.toEqual(["blob:first", "blob:first"]);
		expect(createObjectURL).toHaveBeenCalledOnce();
	} finally {
		registry.cleanup();
		Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
		Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: originalRevokeObjectURL });
	}

	expect(revokeObjectURL).toHaveBeenCalledWith("blob:first");
});

describe("runtime attachments", () => {
	test("db opens a DuckDB client over its own runtime's attachments", async () => {
		const createObjectURL = vi
			.spyOn(URL, "createObjectURL")
			.mockImplementation((blob) => (blob instanceof Blob ? `blob:${blob.size}` : "blob:media"));
		const revokeObjectURL = vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
		const terminate = vi.fn(async () => {});
		const DuckDBClient = {
			from: vi.fn(async (files: Array<{ name: string; href: string }>) => ({ files, terminate })),
		};
		const first = registerAttachments({ "sales.csv": { url: "data:text/csv,a%0A1" } });
		const second = registerAttachments({ "other.csv": { url: "data:text/csv,b%0A22" } });
		const runtime = createRuntime(document.createElement("div"), baseOptions, first);
		createRuntime(document.createElement("div"), baseOptions, second).runtime.dispose();
		const dispose = createRuntimeCleanup(runtime, first);
		runtime.main.define("DuckDBClient", [], () => createDuckDBClient(DuckDBClient, first));
		runtime.main.define("tables", ["db"], (db: RuntimeValue) => db);

		try {
			await expect(runtime.main.value("tables")).resolves.toEqual({
				files: [{ name: "sales.csv", href: "blob:3" }],
				terminate,
			});
		} finally {
			dispose();
			second.cleanup();
			createObjectURL.mockRestore();
			revokeObjectURL.mockRestore();
		}
		await vi.waitFor(() => expect(terminate).toHaveBeenCalledOnce());
	});

	test("resolves percent-encoded FileAttachment names to registered raw names", async () => {
		const registry = registerAttachments({
			"100% complete.csv": {
				url: "data:text/csv;base64,eA==",
				mimeType: "text/csv",
			},
		});
		const FileAttachment = createFileAttachment("", registry);

		try {
			await expect(FileAttachment("100%25 complete.csv").url()).resolves.toBe("data:text/csv;base64,eA==");
		} finally {
			registry.cleanup();
		}
	});

	test("falls back to the notebook base for unregistered malformed percent names", async () => {
		const registry = registerAttachments({});
		const FileAttachment = createFileAttachment("https://example.test/notebook/", registry);

		try {
			const url = await FileAttachment("missing 100% complete.csv").url();
			const parsed = new URL(url);
			expect(parsed.origin).toBe("https://example.test");
			expect(parsed.pathname).toContain("/notebook/");
			expect(parsed.pathname).toContain("missing");
			expect(parsed.pathname).toContain("complete.csv");
		} finally {
			registry.cleanup();
		}
	});

	test("keeps registered attachment URLs stable outside DuckDB", async () => {
		const registry = registerAttachments({
			"data.csv": {
				url: "data:text/csv;base64,eA==",
				mimeType: "text/csv",
			},
		});
		const FileAttachment = createFileAttachment("", registry);

		try {
			await expect(FileAttachment("data.csv").url()).resolves.toBe("data:text/csv;base64,eA==");
		} finally {
			registry.cleanup();
		}
	});

	test.each(["rows.csv", "./rows.csv", "data/../rows.csv", "rows%2Ecsv"])(
		"resolves %s to the attachment registered as rows.csv",
		(name) => {
			const registry = registerAttachments({ "./rows.csv": { url: "data:text/csv,x" } });
			try {
				expect(createFileAttachment("", registry)(name)).toMatchObject({
					name: "rows.csv",
					href: "data:text/csv,x",
				});
			} finally {
				registry.cleanup();
			}
		},
	);

	test("keeps files outside the notebook directory separate between notebooks", () => {
		const first = registerAttachments({ "../shared/x.csv": { url: "data:text/csv,first" } });
		const second = registerAttachments({ "../shared/x.csv": { url: "x.csv" } }, "https://example.test/notebook/");
		const FileAttachment = createFileAttachment("", first);
		expect(FileAttachment("../shared/x.csv").href).toBe("data:text/csv,first");
		expect(createFileAttachment("", second)("../shared/x.csv").href).toBe("https://example.test/notebook/x.csv");
		second.cleanup();
		expect(FileAttachment("../shared/x.csv").href).toBe("data:text/csv,first");
		first.cleanup();
	});

	test("opens DuckDB attachments from a blob URL", async () => {
		vi.spyOn(URL, "createObjectURL").mockReturnValue("blob:sales");
		vi.spyOn(URL, "revokeObjectURL").mockImplementation(() => {});
		const client = { sql: vi.fn() };
		const open = vi.fn().mockResolvedValue(client);
		stubDuckDBClient({ open });
		const registry = registerAttachments({ "sales.duckdb": { url: "data:application/octet-stream,x" } });
		try {
			await expect(createFileAttachment("", registry)("sales.duckdb").duckdb()).resolves.toBe(client);
			expect(open).toHaveBeenCalledExactlyOnceWith({ name: "sales.duckdb", href: "blob:sales" }, undefined);
		} finally {
			registry.cleanup();
		}
	});

	test.each(["registered", "compiled module"])("queries SQLite bytes from a %s attachment", async (origin) => {
		const opened = vi.fn();
		vi.spyOn(library, "SQLite").mockResolvedValue({
			Database: class {
				constructor(bytes: Uint8Array) {
					opened(bytes);
				}
				exec() {
					return [{ columns: ["amount"], values: [[7]] }];
				}
			},
		});
		const url = "data:application/vnd.sqlite3;base64,AQI=";
		const registry = registerAttachments({ "chinook.db": { url } });
		const runtime = createRuntime(document.createElement("div"), baseOptions, registry);
		try {
			const FileAttachment =
				origin === "registered"
					? createFileAttachment("", registry)
					: runtime.runtime.fileAttachments((name: string) => ({ name, url }));
			const client = await FileAttachment("chinook.db").sqlite();
			if (!(client instanceof SQLiteDatabaseClient)) {
				throw new TypeError("Attachments must open the notebook client");
			}
			await expect(client.queryRow("SELECT 7 AS amount")).resolves.toEqual({ amount: 7 });
			expect(opened).toHaveBeenCalledExactlyOnceWith(new Uint8Array([1, 2]));
		} finally {
			createRuntimeCleanup(runtime, registry)();
		}
	});

	test("exposes native SQLite schema records and renderable descriptions", async () => {
		const db: ConstructorParameters<typeof SQLiteDatabaseClient>[0] = {
			exec: vi.fn((query: string) => {
				if (query.includes("pragma_table_list")) {
					return [{ columns: ["schema", "name"], values: [[null, "tracks"]] }];
				}
				if (query.includes("sqlite_master")) {
					return [{ columns: ["name"], values: [["tracks"]] }];
				}
				return [{ columns: ["name", "type", "notnull"], values: [["TrackId", "INTEGER", 1]] }];
			}),
		};
		const client = new SQLiteDatabaseClient(db);

		const tables = await client.describeTables();
		const columns = await client.describeColumns({ table: "tracks" });
		expect(Array.from(tables)).toEqual([{ schema: null, name: "tracks" }]);
		expect(Array.from(columns)).toEqual([
			{
				name: "TrackId",
				type: "integer",
				databaseType: "INTEGER",
				nullable: false,
			},
		]);
		const overview = await client.describe();
		expect(overview).toBeInstanceOf(HTMLTableElement);
		expect(overview.value).toEqual(Object.assign([{ name: "tracks" }], { columns: ["name"] }));
		expect(overview.textContent).toContain("tracks");
		const detail = await client.describe("tracks");
		expect(detail).toBeInstanceOf(HTMLTableElement);
		expect(detail.value[0]).toEqual({ name: "TrackId", type: "INTEGER", notnull: 1 });
		expect(detail.textContent).toContain("TrackId");
	});

	test("queries SQLite through native parameter binding", async () => {
		const exec = vi.fn(() => [{ columns: ["label"], values: [["O'Reilly"]] }]);
		const client = new SQLiteDatabaseClient({ exec });
		const rows = await client.sql`SELECT ${"O'Reilly"} AS label`;
		expect(exec).toHaveBeenCalledExactlyOnceWith("SELECT ? AS label", ["O'Reilly"]);
		expect(Array.from(rows)).toEqual([{ label: "O'Reilly" }]);
		expect(rows.columns).toEqual(["label"]);
	});

	test("serves registered DuckDB attachments through revocable blob URLs", async () => {
		const createObjectURL = vi.fn(() => "blob:registered-data");
		const revokeObjectURL = vi.fn();
		const originalCreateObjectURL = URL.createObjectURL;
		const originalRevokeObjectURL = URL.revokeObjectURL;
		Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
		Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
		const registry = registerAttachments({
			"data.csv": {
				url: "data:text/csv;base64,eA==",
				mimeType: "text/csv",
			},
		});
		const FileAttachment = createFileAttachment("", registry);
		const DuckDBClient = createDuckDBIdentityClient();
		const wrappedDuckDBClient = createDuckDBClient(DuckDBClient, registry);

		try {
			const file = FileAttachment("data.csv");
			const sources = wrappedDuckDBClient.of({ data: file });
			await expect(sources.data.url()).resolves.toBe("blob:registered-data");
			await expect(sources.data.url()).resolves.toBe("blob:registered-data");
			expect(createObjectURL).toHaveBeenCalledOnce();
		} finally {
			registry.cleanup();
			Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
			Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: originalRevokeObjectURL });
		}
		expect(revokeObjectURL).toHaveBeenCalledWith("blob:registered-data");
	});

	test("serves imported DuckDB attachments through revocable blob URLs", async () => {
		const createObjectURL = vi.fn(() => "blob:imported-data");
		const revokeObjectURL = vi.fn();
		const originalCreateObjectURL = URL.createObjectURL;
		const originalRevokeObjectURL = URL.revokeObjectURL;
		Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
		Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
		const registry = registerAttachments({});
		const file = {
			name: "stores@1.csv",
			href: "https://static.example/stores.csv",
			url: vi.fn(async () => "https://static.example/stores.csv"),
			blob: vi.fn(async () => new Blob(["x"], { type: "text/csv" })),
		};
		const DuckDBClient = createDuckDBIdentityClient();
		const wrappedDuckDBClient = createDuckDBClient(DuckDBClient, registry);

		try {
			const sources = wrappedDuckDBClient.of({ stores: file });
			await expect(sources.stores.url()).resolves.toBe("blob:imported-data");
			expect(file.blob).toHaveBeenCalledOnce();
			expect(file.url).not.toHaveBeenCalled();
		} finally {
			registry.cleanup();
			Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
			Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: originalRevokeObjectURL });
		}
		expect(revokeObjectURL).toHaveBeenCalledWith("blob:imported-data");
	});

	test("uses the original attachment URL when cleanup interrupts DuckDB blob creation", async () => {
		const createObjectURL = vi.fn(() => "blob:late-data");
		const revokeObjectURL = vi.fn();
		const originalCreateObjectURL = URL.createObjectURL;
		const originalRevokeObjectURL = URL.revokeObjectURL;
		Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
		Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
		const registry = registerAttachments({});
		const pendingBlob = deferred<Blob>();
		const file = {
			name: "stores@1.csv",
			href: "https://static.example/stores.csv",
			url: vi.fn(async () => "https://static.example/stores.csv"),
			blob: vi.fn(() => pendingBlob.promise),
		};
		const DuckDBClient = createDuckDBIdentityClient();
		const wrappedDuckDBClient = createDuckDBClient(DuckDBClient, registry);

		try {
			const sources = wrappedDuckDBClient.of({ stores: file });
			const url = sources.stores.url();
			registry.cleanup();
			pendingBlob.resolve(new Blob(["x"], { type: "text/csv" }));

			await expect(url).resolves.toBe("https://static.example/stores.csv");
			expect(createObjectURL).not.toHaveBeenCalled();
			expect(revokeObjectURL).not.toHaveBeenCalled();
			expect(registry.blobUrls.size).toBe(0);
		} finally {
			registry.cleanup();
			Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
			Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: originalRevokeObjectURL });
		}
	});

	test("falls back when cleanup runs during DuckDB blob URL creation", async () => {
		const revokeObjectURL = vi.fn();
		const originalCreateObjectURL = URL.createObjectURL;
		const originalRevokeObjectURL = URL.revokeObjectURL;
		const registry = registerAttachments({});
		const createObjectURL = vi.fn(() => {
			registry.cleanup();
			return "blob:disposed-data";
		});
		Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
		Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
		const file = {
			name: "stores@1.csv",
			href: "https://static.example/stores.csv",
			url: vi.fn(async () => "https://static.example/stores.csv"),
			blob: vi.fn(async () => new Blob(["x"], { type: "text/csv" })),
		};
		const DuckDBClient = createDuckDBIdentityClient();
		const wrappedDuckDBClient = createDuckDBClient(DuckDBClient, registry);

		try {
			const sources = wrappedDuckDBClient.of({ stores: file });

			await expect(sources.stores.url()).resolves.toBe("https://static.example/stores.csv");
			expect(revokeObjectURL).toHaveBeenCalledWith("blob:disposed-data");
			expect(registry.blobUrls.size).toBe(0);
		} finally {
			registry.cleanup();
			Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
			Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: originalRevokeObjectURL });
		}
	});

	test("normalizes legacy DuckDBClient array sources", async () => {
		const createObjectURL = vi.fn(() => "blob:imported-data");
		const originalCreateObjectURL = URL.createObjectURL;
		Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
		const registry = registerAttachments({});
		const file = {
			name: "papers@1.csv",
			href: "https://static.example/papers.csv",
			url: vi.fn(async () => "https://static.example/papers.csv"),
			blob: vi.fn(async () => new Blob(["x"], { type: "text/csv" })),
		};
		const DuckDBClient = {
			of: vi.fn((sources: RuntimeValue) => {
				if (!isRuntimeRecord(sources)) {
					throw new TypeError("DuckDB sources must be a named record");
				}
				return sources;
			}),
		};
		const wrappedDuckDBClient = createDuckDBClient(DuckDBClient, registry);

		try {
			const sources = wrappedDuckDBClient.of([["named", file], file, { name: "custom", file }]);
			const named = requireUrlSource(sources.named);
			const papers = requireUrlSource(sources.papers);
			const custom = sources.custom;
			if (!isRuntimeRecord(custom)) {
				throw new TypeError("Custom DuckDB source must be a record");
			}

			await expect(named.url()).resolves.toBe("blob:imported-data");
			await expect(papers.url()).resolves.toBe("blob:imported-data");
			await expect(requireUrlSource(custom.file).url()).resolves.toBe("blob:imported-data");
		} finally {
			registry.cleanup();
			Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
		}
	});
});

function createDuckDBIdentityClient() {
	return {
		of<Sources>(sources: Sources): Sources {
			return sources;
		},
	};
}

interface UrlSource {
	url(): Promise<string>;
}

function isRuntimeRecord(value: RuntimeValue): value is Record<string, RuntimeValue> {
	return isObjectValue(value) && !isCallable(value) && !Array.isArray(value);
}

function requireUrlSource(value: RuntimeValue | undefined): UrlSource {
	if (value !== undefined && isUrlSource(value)) {
		return value;
	}
	throw new TypeError("DuckDB source must provide url()");
}

function isUrlSource(value: RuntimeValue): value is UrlSource {
	return isRuntimeRecord(value) && isCallable(value.url);
}
