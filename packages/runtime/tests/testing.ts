import { library } from "@observablehq/notebook-kit/runtime";
import { vi, type Mock } from "vite-plus/test";

export async function waitFor<T>(read: () => T | undefined, timeoutMs = 1000): Promise<T> {
	const deadline = performance.now() + timeoutMs;
	return new Promise<T>((resolve, reject) => {
		const check = () => {
			let value: T | undefined;
			try {
				value = read();
			} catch (error) {
				reject(error);
				return;
			}
			if (value !== undefined) {
				resolve(value);
			} else if (performance.now() >= deadline) {
				reject(new Error("Timed out waiting for value"));
			} else {
				window.setTimeout(check, 10);
			}
		};
		check();
	});
}

/** Replace the DuckDB client that Notebook Kit loads with the static methods a test exercises. */
export function stubDuckDBClient(methods: Record<string, Mock>): void {
	const client: object = Object.assign(class {}, methods);
	vi.stubGlobal("Worker", class {});
	// SAFETY: Attachments and databases call only the static methods that the test supplies.
	vi.spyOn(library, "DuckDBClient").mockResolvedValue(client as Awaited<ReturnType<typeof library.DuckDBClient>>);
}
