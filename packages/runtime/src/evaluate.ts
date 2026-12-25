import { createCellEvaluation } from "./cell-evaluation";
import type { NotebookSpec } from "@observablehq/notebook-kit";
import { normalizeNotebook } from "./source";
import type { NotebookOrigin, ResolveNotebook, RuntimeProfile } from "./source";
import { analyzeNotebook, notebookDefinedNamesFromAnalysis, notebookDependencyIndexes } from "./graph";
import { inspectAnalysis } from "./inspection";
import type { NotebookInspection } from "./inspection";
import type { AttachmentInfo } from "./attachment-info";
import { createRuntimeSession } from "./session";
import type { RuntimeSession } from "./session";
import { assertNoRuntimeBuiltinCollisions, setRuntimeVariables } from "./environment";
import { defineRuntimeCell } from "./execution";
import { exposedVariableNames, runtimeOutputNames } from "./definition";
import { hostOwnedNames, sourceRuntimeDefinition } from "./ownership";
import { runtimeDocument } from "./scope";
import { selectedIndexes } from "./selection";
import { EvaluationState } from "./state";
import type { NotebookState } from "./state";
import { createCellStateSync } from "./cell-state";
import { affectedIndexes } from "./affected";
import { displayHtml, placeElement } from "./displays";
import { NotebookValues } from "./notebook-values";
import type { DatasetInfo } from "./notebook-values";
import { readNotebook } from "./read";
import type { ReadSelector, ReadOptions, NotebookRead } from "./read";
import { DiagnosticCollector, DiagnosticError } from "./diagnostics";
import type { Diagnostic } from "./diagnostics";
import { readyState } from "./ready";
import type { RuntimeValue, Variables } from "./values";

export type EvaluateOptions = {
	variables?: Variables;
	selection?: ReadonlyArray<number>;
	keys?: ReadonlyArray<string>;
	attachments?: Record<string, AttachmentInfo>;
	baseUrl?: string;
	runtimeProfile?: RuntimeProfile;
	origin?: NotebookOrigin;
	resolveNotebook?: ResolveNotebook;
	document?: Document;
	signal?: AbortSignal;
};

export type EvaluatedNotebook = {
	readonly state: NotebookState;
	readonly inspection: NotebookInspection;
	readonly datasets: ReadonlyArray<DatasetInfo>;
	readonly diagnostics: ReadonlyArray<Diagnostic>;
	discover(options?: {
		signal?: AbortSignal;
	}): Promise<{ datasets: ReadonlyArray<DatasetInfo>; errors: ReadonlyArray<Diagnostic>; pending: boolean }>;
	ready(options?: { signal?: AbortSignal }): Promise<NotebookState>;
	read(selector: ReadSelector, options?: ReadOptions): Promise<NotebookRead>;
	updateVariables(patch: Variables): void;
	replaceVariables(variables: Variables): void;
	dispose(): void;
};

/** Evaluate with native Notebook Kit definitions and observers, without mounting a view. */
export function evaluateNotebook(source: string | NotebookSpec, options: EvaluateOptions = {}): EvaluatedNotebook {
	options.signal?.throwIfAborted();
	const lifetime = new AbortController();
	const signal = options.signal ? AbortSignal.any([options.signal, lifetime.signal]) : lifetime.signal;
	const normalized = normalizeNotebook(source, options);
	const { notebook, runtimeProfile, origin } = normalized;
	const keys = options.keys ?? [];
	const analysis = analyzeNotebook(notebook, keys, normalized);
	const inspection = inspectAnalysis(notebook, analysis, {
		...options,
		theme: normalized.theme,
		runtimeProfile,
		origin,
	});
	const selected = selectedIndexes(options.selection, notebook.cells.length);
	const indexes = notebookDependencyIndexes(analysis, selected);
	const names = notebookDefinedNamesFromAnalysis(analysis);
	const state = new EvaluationState(true, signal);
	const diagnostics = new DiagnosticCollector();
	const values = new NotebookValues();
	const page = options.document ?? document;
	const root = page.createElement("div");
	page.body.append(root);
	const baseUrl = options.baseUrl || "https://observablehq.com/";
	let variables = { ...options.variables };
	let session: RuntimeSession | undefined;
	let displays = new Map<number, () => Promise<string>>();
	let generation = new AbortController();
	let attempt = 0;
	let disposed = false;
	const variableNamesOwned = (name: string) => Object.hasOwn(variables, name);

	const requireSession = () => {
		if (disposed || !session) {
			throw new Error("Notebook evaluation is closed");
		}
		return session;
	};
	const start = () => {
		generation.abort();
		session?.dispose();
		session = undefined;
		generation = new AbortController();
		const active = AbortSignal.any([signal, generation.signal]);
		values.reset();
		displays = new Map();
		root.replaceChildren();
		diagnostics.clear();
		attempt = state.start();
		state.syncGraph(attempt, analysis, indexes, keys);
		session = createRuntimeSession(root, {
			variables,
			attachments: options.attachments ?? {},
			baseUrl,
			runtimeProfile,
			origin,
			resolveNotebook: options.resolveNotebook,
			headless: true,
		});
		const runtime = session.runtime;
		const variableNames = new Set(Object.keys(variables));
		state.begin(attempt, selected);
		for (const entry of analysis.cells) {
			const { index, cell, graph } = entry;
			if (!indexes.has(index)) {
				continue;
			}
			const capture = selected.has(index);
			const currentAttempt = attempt;
			const sync = createCellStateSync({
				begin: (channel, revision) => state.beginCell(currentAttempt, index, channel, revision),
				settle: (token, result) => state.settleCell(token, result),
			});
			const evaluation = createCellEvaluation({
				cell: { index, id: cell.id, key: keys[index] ?? "", mode: cell.mode, source: cell.value },
				signal: active,
				values,
				diagnostics,
				defines: graph.defines,
				notebookNames: names,
				sync: capture ? sync : undefined,
			});
			const report = <Cause>(cause: Cause, origin: "notebook" | "runtime" = "notebook") =>
				evaluation.report(
					cause,
					{
						origin,
						phase: "evaluation",
						component: "packages/runtime/src/evaluate.ts",
						operation: origin === "runtime" ? "define cell" : "evaluate cell",
					},
					"evaluation",
				);
			if (!entry.definition) {
				values.register(index, [...new Set([...graph.defines, ...graph.runtimeOutputs])], graph.defines);
				evaluation.analysisFailure(entry.error);
				continue;
			}
			const definition = entry.definition;
			const exposed = exposedVariableNames(definition);
			const owned = definition.autoview
				? exposed.filter((name) => variableNames.has(name))
				: hostOwnedNames(definition, exposed, variableNames);
			const allOwned = owned.length > 0 && owned.length === exposed.length;
			const runtimeNames = allOwned && definition.autoview ? [] : runtimeOutputNames(definition);
			values.register(index, [...new Set([...exposed, ...runtimeNames])], exposed);
			const anonymous = exposed.length === 0;
			const output = root.ownerDocument.createElement("div");
			root.append(output);
			let displayed: Array<RuntimeValue> = [];
			displays.set(index, async () => {
				if (definition.rootInput !== undefined) {
					return output.innerHTML;
				}
				const shown = allOwned && definition.autodisplay ? owned.map((name) => variables[name]) : displayed;
				return displayHtml(shown, cell.mode === "sql" ? "table" : "default");
			});
			if (capture) {
				sync.configure(exposed, !allOwned);
			}
			const displayObserver = {
				pending() {
					if (active.aborted) {
						return;
					}
					diagnostics.clearCell(index);
					displayed = [];
					if (definition.rootInput === undefined) {
						output.replaceChildren();
					}
					if (anonymous) {
						values.pending(index, null);
					}
					if (capture) {
						sync.pending("display");
					}
				},
				fulfilled(value: RuntimeValue) {
					if (active.aborted) {
						return;
					}
					if (definition.autodisplay) {
						displayed = [value];
						output.replaceChildren();
						placeElement(output, value);
					}
					if (anonymous) {
						values.fulfilled(index, null, value);
					}
					if (capture) {
						sync.fulfilled("display", anonymous ? keys[index] || undefined : undefined, value);
					}
				},
				rejected<Cause>(cause: Cause) {
					if (active.aborted) {
						return;
					}
					const diagnostic = report(cause);
					if (anonymous) {
						values.rejected(index, null, cause, diagnostic);
					}
					if (capture) {
						sync.rejected("display", new DiagnosticError(diagnostic), "evaluation");
					}
				},
			};
			try {
				if (!allOwned) {
					defineRuntimeCell(
						runtime,
						output,
						cell,
						{ ...sourceRuntimeDefinition(definition, owned), display: false },
						(display) => ({ ...displayObserver, _error: false, _node: display.root }),
						{
							document: runtimeDocument(runtime),
							notebookNames: names,
							runtimeProfile,
							// A run that newer inputs supersede keeps its own list, which nothing reads.
							onRun: () => {
								const run: Array<RuntimeValue> = [];
								displayed = run;
								return (value) => {
									run.push(value);
									if (displayed === run) {
										placeElement(output, value);
									}
								};
							},
						},
					);
				}
				evaluation.observeVariables(runtime, exposed, runtimeNames);
			} catch (error) {
				const diagnostic = report(error, "runtime");
				values.fail(index, error, diagnostic);
				if (capture) {
					sync.fail(new DiagnosticError(diagnostic), "evaluation");
				}
			}
		}
		// Host values take precedence over viewof and mutable derived variables too.
		setRuntimeVariables(runtime, variables);
	};
	const dispose = () => {
		if (disposed) {
			return;
		}
		disposed = true;
		generation.abort();
		lifetime.abort();
		session?.dispose();
		session = undefined;
		state.close();
		values.reset();
		root.remove();
		diagnostics.close();
	};
	signal.addEventListener("abort", dispose, { once: true });
	const restart = () => {
		try {
			start();
		} catch (error) {
			dispose();
			throw error;
		}
	};
	restart();
	return {
		get state() {
			return state.state;
		},
		get inspection() {
			return inspection;
		},
		get datasets() {
			return values.datasets();
		},
		get diagnostics() {
			return diagnostics.errors;
		},
		async ready(readyOptions = {}) {
			requireSession();
			return readyState(
				state,
				diagnostics,
				readyOptions.signal ? AbortSignal.any([signal, readyOptions.signal]) : signal,
			);
		},
		async discover(discoveryOptions = {}) {
			requireSession();
			const active = discoveryOptions.signal ? AbortSignal.any([signal, discoveryOptions.signal]) : signal;
			await values.settle(active);
			return { datasets: values.datasets(), errors: diagnostics.errors, pending: values.isPending };
		},
		async read(selector, readOptions = {}) {
			const core = requireSession();
			return readNotebook(selector, readOptions, {
				values,
				inspection,
				attachments: core.attachments,
				baseUrl,
				signal: AbortSignal.any([signal, generation.signal]),
				displayHtml: async (index) => displays.get(index)?.(),
			});
		},
		updateVariables(patch) {
			const { runtime } = requireSession();
			assertNoRuntimeBuiltinCollisions(runtime, patch);
			if (!Object.keys(patch).length) {
				return;
			}
			const newView = Object.keys(patch).some((name) => analysis.viewNames.has(name) && !variableNamesOwned(name));
			if (newView) {
				variables = { ...variables, ...patch };
				state.invalidate(true);
				restart();
				return;
			}
			const affected = affectedIndexes(runtime, analysis, new Set(Object.keys(patch)));
			for (const index of affected) {
				diagnostics.clearCell(index);
			}
			values.invalidate(affected);
			state.beginInput(attempt, affected);
			variables = { ...variables, ...patch };
			setRuntimeVariables(runtime, patch);
		},
		replaceVariables(next) {
			assertNoRuntimeBuiltinCollisions(requireSession().runtime, next);
			variables = { ...next };
			state.invalidate(true);
			restart();
		},
		dispose,
	};
}
