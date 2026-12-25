import type { NotebookRuntime } from "@observablehq/notebook-kit/runtime";
import type { ModuleDefinition } from "@observablehq/runtime";
import { notebookSourceUrl, resolveNotebookReference } from "./import-code";
import type { ImportModule } from "./import-code";
import { bindRuntimeImporter } from "./module-context";
import { createNotebookModule } from "./module-definition";
import type { LoadedNotebook } from "./module-definition";
import { isDocument, normalizeNotebook } from "./source";
import type { NotebookOrigin, ResolveNotebook } from "./source";

export function connectNotebookImports(
	runtime: NotebookRuntime,
	root: HTMLElement,
	resolve: ResolveNotebook | undefined,
	origin: NotebookOrigin = {},
	headless = false,
): () => void {
	const lifetime = new AbortController();
	const sources = new Map<string, Promise<LoadedNotebook>>();
	const definitions = new Map<string, ModuleDefinition>();
	const cleanups: Array<() => void> = [];
	const loader =
		(parent: NotebookOrigin): ImportModule =>
		async (requested) => {
			lifetime.signal.throwIfAborted();
			if (!resolve) {
				throw new Error(`Notebook import ${requested} requires a resolveNotebook source loader`);
			}
			const reference = resolveNotebookReference(requested, parent);
			let pending = sources.get(reference);
			if (!pending) {
				pending = resolve(reference, { requested, signal: lifetime.signal }).then((record) => ({
					...normalizeNotebook(record.source, record),
					baseUrl: record.baseUrl ?? (isDocument(record.source) ? notebookSourceUrl(reference) : undefined),
				}));
				sources.set(reference, pending);
				pending.catch(() => {
					if (sources.get(reference) === pending) {
						sources.delete(reference);
					}
				});
			}
			const record = await pending;
			lifetime.signal.throwIfAborted();
			const resolutions = { ...parent.resolutions, ...record.origin?.resolutions };
			const context = { ...record.origin, resolutions };
			const key = JSON.stringify([
				context.id ?? reference,
				context.version,
				record.runtimeProfile,
				Object.entries(resolutions).sort(([a], [b]) => a.localeCompare(b)),
				// Hosts can supply one document twice with different files.
				Object.entries(record.attachments).map(([name, { url }]) => [name, url]),
			]);
			let define = definitions.get(key);
			if (!define) {
				define = createNotebookModule(root, record, loader(context), lifetime.signal, cleanups, headless);
				definitions.set(key, define);
			}
			return { default: define };
		};
	bindRuntimeImporter(runtime, loader(origin));
	return () => {
		lifetime.abort();
		bindRuntimeImporter(runtime, undefined);
		for (const cleanup of cleanups) {
			cleanup();
		}
		cleanups.length = 0;
		sources.clear();
		definitions.clear();
	};
}
