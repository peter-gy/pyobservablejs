import { library } from "@observablehq/notebook-kit/runtime";
import { vi } from "vite-plus/test";
import type { Mock } from "vite-plus/test";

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
	// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The code under test calls only the supplied static methods.
	vi.spyOn(library, "DuckDBClient").mockResolvedValue(client as Awaited<ReturnType<typeof library.DuckDBClient>>);
}

export function deferred<T>(): { promise: Promise<T>; resolve(value: T): void } {
	let settle: ((value: T) => void) | undefined;
	const promise = new Promise<T>((resolve) => {
		settle = resolve;
	});
	return { promise, resolve: (value) => settle?.(value) };
}
