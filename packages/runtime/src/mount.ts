import { PendingDisplays } from "./displays";
import { readyState } from "./ready";
import { selectedIndexes } from "./selection";
import type { NotebookOrigin, ResolveNotebook } from "./source";
import type { Notebook, NotebookSpec } from "@observablehq/notebook-kit";
import { normalizeNotebook } from "./source";
import type { AttachmentInfo } from "./attachment-info";
import { notebookViewIndexes, renderNotebookView } from "./composition";
import type { RenderSession } from "./composition";
import { CLASS_NAMES, createNotebookRoot, prepareNotebookShell, showNotebookError } from "./dom";
import { assertNoRuntimeBuiltinCollisions } from "./environment";
import type { NotebookOptions } from "./environment";
import type { RuntimeProfile } from "./source";
import { affectedIndexes } from "./affected";
import { analyzeNotebook, notebookAffectedIndexes, notebookViewNamesFromAnalysis } from "./graph";
import type { NotebookAnalysis } from "./graph";
import { createRuntimeInputs } from "./inputs";
import { createRuntimeSession } from "./session";
import { EvaluationState } from "./state";
import type { NotebookState } from "./state";
import { styleNotebook } from "./themes";
import type { Theme } from "./themes";
import { createRuntimeViewSync, writeProgrammaticViewValue } from "./view-inputs";
import type { RuntimeValue, Variables } from "./values";
import { inspectAnalysis } from "./inspection";
import type { NotebookInspection } from "./inspection";
import { NotebookValues } from "./notebook-values";
import type { DatasetInfo } from "./notebook-values";
import { readNotebook } from "./read";
import type { ReadSelector, ReadOptions, NotebookRead } from "./read";
import { createDiagnostic, DiagnosticCollector, DiagnosticError } from "./diagnostics";
import type { Diagnostic, DiagnosticContext } from "./diagnostics";

export type MountOptions = {
	origin?: NotebookOrigin;
	resolveNotebook?: ResolveNotebook;
	variables?: Variables;
	inputs?: Variables;
	selection?: ReadonlyArray<number>;
	keys?: ReadonlyArray<string>;
	attachments?: Record<string, AttachmentInfo>;
	baseUrl?: string;
	runtimeProfile?: RuntimeProfile;
	/** Overrides the source's theme. Null continues the page around the notebook. */
	theme?: Theme | null;
	showSource?: boolean;
	captureState?: boolean;
	signal?: AbortSignal;
	onState?(state: NotebookState): void;
	onInput?(name: string, value: RuntimeValue): void;
	onDatasets?(datasets: ReadonlyArray<DatasetInfo>): void;
	onDiagnostics?(errors: ReadonlyArray<Diagnostic>): void;
};

export type MountedNotebook = {
	readonly state: NotebookState;
	readonly inspection: NotebookInspection | null;
	readonly datasets: ReadonlyArray<DatasetInfo>;
	readonly diagnostics: ReadonlyArray<Diagnostic>;
	discover(options?: {
		signal?: AbortSignal;
	}): Promise<{ datasets: ReadonlyArray<DatasetInfo>; errors: ReadonlyArray<Diagnostic>; pending: boolean }>;
	ready(options?: { signal?: AbortSignal }): Promise<NotebookState>;
	read(selector: ReadSelector, options?: ReadOptions): Promise<NotebookRead>;
	updateVariables(patch: Variables): void;
	replaceVariables(variables: Variables): void;
	setInputs(inputs: Variables): void;
	/** Restyle the notebook without evaluating it again. */
	setTheme(theme: Theme | null): void;
	dispose(): void;
};

type PreparedNotebook = {
	notebook: Notebook;
	analysis: NotebookAnalysis;
	selected: ReadonlySet<number>;
	indexes: ReadonlySet<number>;
	inspection: NotebookInspection;
};

const mountedElements = new WeakSet<HTMLElement>();

export function mountNotebook(
	el: HTMLElement,
	source: string | NotebookSpec,
	options: MountOptions = {},
): MountedNotebook {
	options.signal?.throwIfAborted();
	if (mountedElements.has(el)) {
		throw new Error("Notebook element already has a live mount");
	}
	mountedElements.add(el);
	const ownsHostClass = !el.classList.contains(CLASS_NAMES.host);
	const lifetime = new AbortController();
	const signal = options.signal ? AbortSignal.any([options.signal, lifetime.signal]) : lifetime.signal;
	const diagnostics = new DiagnosticCollector(options.onDiagnostics);
	const callbackError = <Cause>(cause: Cause, operation: string) =>
		diagnostics.report(
			createDiagnostic(cause, {
				origin: "runtime",
				phase: "rendering",
				component: "packages/runtime/src/mount.ts",
				operation,
			}),
		);
	const state = new EvaluationState(
		options.captureState ?? true,
		signal,
		options.onState
			? (snapshot) => {
					try {
						options.onState?.(snapshot);
					} catch (error) {
						callbackError(error, "onState");
					}
				}
			: undefined,
	);
	const notifyDatasets = options.onDatasets;
	const values = new NotebookValues(
		notifyDatasets
			? (datasets) => {
					if (!signal.aborted) {
						try {
							notifyDatasets(datasets);
						} catch (error) {
							callbackError(error, "onDatasets");
						}
					}
				}
			: undefined,
	);
	const keys = [...(options.keys ?? [])];
	let prepared: PreparedNotebook | undefined;
	let variables = { ...options.variables };
	let inputs = { ...options.inputs };
	let current: AbortController | undefined;
	let session: RenderSession | undefined;
	let disposed = false;
	let displays = new PendingDisplays();
	let { theme } = options;
	let restyle: ((theme: Theme | null) => void) | undefined;
	let beginCurrentInput: ((names: ReadonlySet<string>) => void) | undefined;

	const dispose = () => {
		if (disposed) {
			return;
		}
		disposed = true;
		current?.abort();
		state.close();
		values.reset();
		lifetime.abort();
		diagnostics.close();
		el.replaceChildren();
		if (ownsHostClass) {
			el.classList.remove(CLASS_NAMES.host);
		}
		mountedElements.delete(el);
	};
	signal.addEventListener("abort", dispose, { once: true });

	const render = () => {
		if (disposed) {
			return;
		}
		diagnostics.clear();
		current?.abort();
		values.reset();
		current = new AbortController();
		const attemptSignal = AbortSignal.any([signal, current.signal]);
		const attempt = state.start();
		session = undefined;
		displays = new PendingDisplays();
		try {
			if (!prepared) {
				const normalized = normalizeNotebook(source, options);
				options = { ...options, runtimeProfile: normalized.runtimeProfile, origin: normalized.origin };
				const { notebook } = normalized;
				if (theme === undefined) {
					({ theme } = normalized);
				}
				const selected = selectedIndexes(options.selection, notebook.cells.length);
				const analysis = analyzeNotebook(notebook, [], options);
				prepared = {
					notebook,
					analysis,
					selected,
					indexes: notebookViewIndexes(analysis, selected),
					inspection: inspectAnalysis(notebook, analysis, { ...options, theme: normalized.theme, keys }),
				};
			}
			const { notebook, analysis, selected, indexes } = prepared;
			state.syncGraph(attempt, analysis, indexes, keys);
			prepareNotebookShell(el);
			const root = createNotebookRoot(el);
			restyle = styleNotebook(root, theme ?? null, attemptSignal);
			const runtimeOptions: NotebookOptions = {
				variables,
				attachments: options.attachments ?? {},
				baseUrl: options.baseUrl ?? el.ownerDocument.baseURI,
				runtimeProfile: options.runtimeProfile,
				origin: options.origin,
				resolveNotebook: options.resolveNotebook,
				showSource: options.showSource ?? false,
			};
			const core = createRuntimeSession(root, runtimeOptions);
			attemptSignal.addEventListener(
				"abort",
				() => {
					try {
						core.dispose();
					} catch (error) {
						callbackError(error, "dispose runtime");
					}
				},
				{ once: true },
			);
			const beginInput = (names: ReadonlySet<string>) => {
				const affected = affectedIndexes(core.runtime, analysis, names);
				for (const index of affected) {
					diagnostics.clearCell(index);
				}
				values.invalidate(affected);
				state.beginInput(attempt, affected);
			};
			beginCurrentInput = beginInput;
			const inputError = <Cause>(name: string, cause: Cause, component: string, operation: string) => {
				const target = analysis.cells.find((entry) => entry.viewName === name || entry.graph.defines.includes(name));
				const context: DiagnosticContext = {
					origin: "runtime",
					phase: "evaluation",
					component,
					operation,
					variable: name,
				};
				const diagnostic = createDiagnostic(
					cause,
					target
						? {
								...context,
								cell: {
									index: target.index,
									id: target.cell.id,
									key: keys[target.index] ?? "",
									mode: target.cell.mode,
									source: target.cell.value,
								},
							}
						: context,
				);
				diagnostics.report(diagnostic);
				if (attemptSignal.aborted) {
					return;
				}
				for (const index of notebookAffectedIndexes(analysis, new Set([name]))) {
					values.fail(index, cause, diagnostic);
				}
				state.fail(attempt, new DiagnosticError(diagnostic), "evaluation");
			};
			const variablesSync = createRuntimeInputs({
				runtime: core.runtime,
				variables,
				viewNames: notebookViewNamesFromAnalysis(analysis),
				signal: attemptSignal,
				onVariablesChange(next) {
					variables = next;
					runtimeOptions.variables = next;
				},
				onReplace() {
					diagnostics.clear();
					state.invalidate(true);
					render();
				},
				onError: (name, cause) => inputError(name, cause, "packages/runtime/src/inputs.ts", "write input"),
				writeViewValue: writeProgrammaticViewValue,
			});
			const viewSync = createRuntimeViewSync({
				variables: variablesSync,
				initialValues: inputs,
				signal: attemptSignal,
				onChange: beginInput,
				onError: (name, cause, operation) => inputError(name, cause, "packages/runtime/src/view-inputs.ts", operation),
				onInput(name, value) {
					inputs = { ...inputs, [name]: value };
					try {
						options.onInput?.(name, value);
					} catch (error) {
						callbackError(error, "onInput");
					}
				},
			});
			session = {
				root,
				runtime: core.runtime,
				options: runtimeOptions,
				variablesSync,
				viewSync,
				signal: attemptSignal,
				values,
				attachments: core.attachments,
				diagnostics,
				displays,
			};
			renderNotebookView({
				notebook,
				selectedIndexes: selected,
				renderIndexes: indexes,
				analysis,
				session,
				readback: state,
				attempt,
				cellKeys: keys,
			});
		} catch (error) {
			diagnostics.report(
				createDiagnostic(error, {
					origin: "runtime",
					phase: "rendering",
					component: "packages/runtime/src/mount.ts",
					operation: "mount notebook",
				}),
			);
			showNotebookError(el, error, signal, theme);
			state.fail(attempt, error, "rendering");
			current.abort();
		}
	};
	const commitDisplays = async (active: AbortSignal) => {
		try {
			await displays.committed(active);
		} catch (error) {
			if (active.aborted) {
				throw new DOMException("Notebook ready cancelled", "AbortError");
			}
			const diagnostic = createDiagnostic(error, {
				origin: "runtime",
				phase: "rendering",
				component: "packages/runtime/src/displays.ts",
				operation: "render displayed values",
			});
			throw new DiagnosticError(diagnostics.report(diagnostic));
		}
	};
	const clearInputs = (names: ReadonlySet<string>) => {
		for (const name of names) {
			delete inputs[name];
		}
		session?.viewSync.clear(names);
	};
	const requireSession = () => {
		if (disposed) {
			throw new Error("Notebook mount is disposed");
		}
		if (!session || session.signal.aborted) {
			throw new Error("Notebook mount has no active runtime");
		}
		return session;
	};
	render();
	return {
		get state() {
			return state.state;
		},
		get inspection() {
			return disposed ? null : (prepared?.inspection ?? null);
		},
		get datasets() {
			return values.datasets();
		},
		get diagnostics() {
			return diagnostics.errors;
		},
		async ready(readyOptions = {}) {
			if (disposed) {
				throw new Error("Notebook mount is disposed");
			}
			if (!state.captureState) {
				throw new TypeError("Notebook ready requires captureState: true");
			}
			const active = readyOptions.signal ? AbortSignal.any([signal, readyOptions.signal]) : signal;
			const settled = await readyState(state, diagnostics, active);
			await commitDisplays(active);
			return settled;
		},
		async discover(discoveryOptions = {}) {
			requireSession();
			const active = discoveryOptions.signal ? AbortSignal.any([signal, discoveryOptions.signal]) : signal;
			await values.settle(active);
			return { datasets: values.datasets(), errors: diagnostics.errors, pending: values.isPending };
		},
		read(selector, readOptions = {}) {
			try {
				const active = requireSession();
				if (!prepared) {
					throw new Error("Notebook source could not be prepared");
				}
				return readNotebook(selector, readOptions, {
					values,
					inspection: prepared.inspection,
					attachments: active.attachments,
					baseUrl: active.options.baseUrl,
					signal: active.signal,
					async displayHtml(index) {
						await commitDisplays(active.signal);
						const id = `cell-${prepared?.notebook.cells[index]?.id}`;
						return Array.from(active.root.querySelectorAll(".observablehq--cell")).find((cell) => cell.id === id)
							?.innerHTML;
					},
				});
			} catch (error) {
				return Promise.reject(error);
			}
		},
		updateVariables(patch) {
			const active = requireSession();
			assertNoRuntimeBuiltinCollisions(active.runtime, patch);
			const names = new Set(Object.keys(patch));
			clearInputs(names);
			beginCurrentInput?.(names);
			active.variablesSync.set(patch);
		},
		replaceVariables(next) {
			const active = requireSession();
			assertNoRuntimeBuiltinCollisions(active.runtime, next);
			clearInputs(new Set([...Object.keys(variables), ...Object.keys(next)]));
			active.variablesSync.replace(next);
		},
		setInputs(next) {
			const active = requireSession();
			inputs = { ...next };
			active.viewSync.set(inputs);
		},
		setTheme(next) {
			requireSession();
			theme = next;
			restyle?.(next);
		},
		dispose,
	};
}
