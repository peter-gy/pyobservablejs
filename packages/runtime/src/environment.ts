import { NotebookRuntime, library, main as kit, runtime as kitRuntime } from "@observablehq/notebook-kit/runtime";
import type { Module, RuntimeLibrary } from "@observablehq/runtime";
import { Library } from "@observablehq/stdlib";
import { html, svg } from "htl";
import {
	createClassicFileAttachment,
	createFileAttachment,
	createQueryHelper,
	extendRuntimeFileAttachments,
	loadDuckDBClient,
	SQLiteDatabaseClient,
} from "./attachments";
import type { AttachmentRegistry } from "./attachments";
import type { NotebookOrigin, ResolveNotebook, RuntimeProfile } from "./source";
import type { AttachmentInfo } from "./attachment-info";
import { bindRuntimeScope, cleanupRuntimeScope, createRuntimeScope, createScopedGenerators } from "./scope";
import { createVariableBuiltins, runtimeValue } from "./values";
import type { Variables, RuntimeValue } from "./values";

export type RuntimeOptions = {
	origin?: NotebookOrigin;
	resolveNotebook?: ResolveNotebook;
	attachments: Record<string, AttachmentInfo>;
	baseUrl: string;
	variables: Variables;
	runtimeProfile?: RuntimeProfile;
	headless?: boolean;
};

export type NotebookOptions = RuntimeOptions & {
	showSource: boolean;
};

type NotebookRuntimeBuiltins = NonNullable<ConstructorParameters<typeof NotebookRuntime>[0]>;
const RUNTIME_CORE_NAMES = ["@variable", "invalidation", "visibility"] as const;
const DATABASE_NAMES = ["db", "vg"] as const;
const builtinNamesByRuntime = new WeakMap<NotebookRuntime, ReadonlySet<string>>();
const observableRequire = Symbol.for("@pyobservablejs/runtime/observable-require/v1");

export function createRuntime(
	root: HTMLElement,
	options: RuntimeOptions,
	attachmentRegistry: AttachmentRegistry,
): NotebookRuntime {
	const { builtins, scope } = createRuntimeBuiltins(root, options, attachmentRegistry);
	const builtinNames = new Set([...RUNTIME_CORE_NAMES, ...Object.keys(builtins)]);
	assertNoBuiltinCollisions(options.variables, builtinNames);
	const variableBuiltins = createVariableBuiltins(options.variables);
	const runtime = new NotebookRuntime(toNotebookRuntimeBuiltins({ ...builtins, ...variableBuiltins }));
	bindDatabaseBuiltins(runtime.main, attachmentRegistry);
	// Module builtins shadow the runtime builtins that carry variables.
	for (const name of DATABASE_NAMES) {
		const variable = variableBuiltins[name];
		if (variable) {
			runtime.main.builtin(name, [], variable);
		}
	}
	builtinNamesByRuntime.set(runtime, builtinNames);
	extendRuntimeFileAttachments(runtime, attachmentRegistry);
	bindRuntimeScope(runtime, scope);
	return runtime;
}

/**
 * Notebook Kit defines `db` and `vg` on its main module, with `db` over every
 * file registered on the page. Each notebook module gets its own pair: `db`
 * reads that notebook's attachments, and `vg` plots from that `db`.
 */
export function bindDatabaseBuiltins(module: Module, registry: AttachmentRegistry): void {
	module.builtin("db", ...kitRuntime.fileDatabase(registry.files.values()));
	const vg = kit._builtins.get("vg");
	if (vg) {
		module.builtin("vg", ...vg);
	}
}

export function createRuntimeBuiltins(
	root: HTMLElement,
	options: RuntimeOptions,
	attachmentRegistry: AttachmentRegistry,
) {
	const scope = createRuntimeScope(root, options.baseUrl);
	const scopedGenerators = createScopedGenerators(root);
	const createFiles = options.runtimeProfile === "observable" ? createClassicFileAttachment : createFileAttachment;
	const builtins: RuntimeLibrary = {
		...selectRuntimeLibrary(options.runtimeProfile),
		DuckDBClient: () => loadDuckDBClient(attachmentRegistry, options.runtimeProfile),
		FileAttachment: () => createFiles(options.baseUrl, attachmentRegistry, options.headless),
		SQLite: library.SQLite,
		SQLiteDatabaseClient: () => SQLiteDatabaseClient,
		document: () => scope.document,
		width: options.headless ? () => 640 : () => runtimeValue(library.Generators().width(root)),
		dark: options.headless ? () => false : () => runtimeValue(scopedGenerators.dark()),
	};
	if (options.headless) {
		builtins.display = () => (value: RuntimeValue) => value;
		builtins.view = () => library.Generators().input;
	}
	if (options.runtimeProfile !== "observable") {
		Object.assign(builtins, { Generators: () => scopedGenerators });
	}
	return { builtins, scope };
}

export function assertNoRuntimeBuiltinCollisions(runtime: NotebookRuntime, variables: Variables): void {
	const builtinNames = builtinNamesByRuntime.get(runtime);
	if (!builtinNames) {
		throw new Error("Runtime builtin metadata is unavailable");
	}
	assertNoBuiltinCollisions(variables, builtinNames);
}

function selectRuntimeLibrary(profile: RuntimeProfile = "notebook-kit"): RuntimeLibrary {
	if (profile !== "observable") {
		// Data cells of classic documents query their source with the classic helper.
		return Object.assign({}, library, { __query: createQueryHelper });
	}
	// HTML cells compile to htl, so the page has it without a request.
	return Object.assign({}, library, createClassicLibrary(), { __query: createQueryHelper, htl: () => ({ html, svg }) });
}

function createClassicLibrary(): Library {
	// d3-require pairs a global AMD callback with its module queue. Independently
	// loaded bundles must share that loader before creating classic libraries.
	// SAFETY: This versioned symbol stores the upstream loader across bundle instances.
	const realm = globalThis as typeof globalThis & { [observableRequire]?: typeof Library.require };
	Library.require = realm[observableRequire] ??= Library.require;
	return new Library();
}

function toNotebookRuntimeBuiltins(builtins: RuntimeLibrary): NotebookRuntimeBuiltins {
	// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- Observable Runtime accepts definitions and constant values.
	return builtins as NotebookRuntimeBuiltins;
}

function assertNoBuiltinCollisions(variables: Variables, builtinNames: ReadonlySet<string>): void {
	const collisions = Object.keys(variables)
		.filter((name) => builtinNames.has(name))
		.sort();
	if (collisions.length > 0) {
		throw new Error(`Variables cannot override Observable runtime builtins: ${collisions.join(", ")}`);
	}
}

export function setRuntimeVariables(runtime: NotebookRuntime, variables: Variables): void {
	const definitions = createVariableBuiltins(variables);
	for (const [name, define] of Object.entries(definitions)) {
		try {
			runtime.main.redefine(name, [], define);
		} catch (error) {
			if (!isUnknownRuntimeVariable(error, name)) {
				throw error;
			}
			runtime.main.define(name, [], define);
		}
	}
}

function isUnknownRuntimeVariable(cause: unknown, name: string): boolean {
	return cause instanceof Error && cause.message === `${name} is not defined`;
}

export function createRuntimeCleanup(runtime: NotebookRuntime, attachmentRegistry: AttachmentRegistry): () => void {
	let disposed = false;
	return () => {
		if (disposed) {
			return;
		}
		disposed = true;
		cleanupRuntimeScope(runtime);
		runtime.runtime.dispose();
		attachmentRegistry.cleanup();
	};
}
