import { connectNotebookSources } from "./imports";
import { isNumber, isString } from "@pyobservablejs/runtime/values";
import type { RenderProps } from "@anywidget/types";
import { mountNotebook, showNotebookError } from "@pyobservablejs/runtime";
import type { MountedNotebook, RuntimeValue, Variables } from "@pyobservablejs/runtime";
import {
	isRecord,
	readNotebookOptions,
	readNotebookSource,
	readNotebookTheme,
	readNotebookSessionRef,
	readSelectedCellIndexes,
	readVariables,
	readWireValues,
	SESSION_MODEL_CHANGE_EVENTS,
	VIEW_MODEL_CHANGE_EVENTS,
} from "./model";
import type { AnyWidgetModel, WidgetModel } from "./model";
import { ReadbackPublisher } from "./readback";
import { connectRequests } from "./requests";
import type { ReadySnapshot } from "./requests";
import { isWritableSyncedViewValue, reviveSyncedValue, sameWireValue, toWireValue } from "@pyobservablejs/protocol";
import type { WireValues } from "@pyobservablejs/protocol";
import type { DiagnosticContext, DiagnosticPublisher, DiagnosticScope } from "./errors";

export function renderNotebookViewModel(props: RenderProps<WidgetModel>, diagnostics: DiagnosticPublisher): void {
	let current = new AbortController();
	const previousSequence = props.model.get("_diagnostics")?.sequence;
	let appliedSequence =
		isNumber(previousSequence) && Number.isSafeInteger(previousSequence) && previousSequence >= 0
			? previousSequence
			: 0;
	let scope = diagnostics.start(() => appliedSequence);
	let publisher: ReadbackPublisher | undefined;
	let failed = false;
	const fail = (cause: unknown, context: DiagnosticContext) => {
		if (props.signal.aborted || failed) {
			return;
		}
		failed = true;
		scope.report(cause, context);
		diagnostics.flush();
		publisher?.fail(cause);
		current.abort();
		showNotebookError(props.el, cause, props.signal);
	};
	try {
		publisher = new ReadbackPublisher(props.model, props.signal, {
			update: (errors) => scope.replace("serialization", errors),
			fail: (cause) =>
				fail(cause, {
					phase: "transport",
					component: "packages/widget/src/readback.ts",
					operation: "publish readback",
				}),
		});
	} catch (error) {
		fail(error, { phase: "transport", component: "packages/widget/src/model.ts", operation: "read view options" });
		return;
	}
	const readback = publisher;
	const rerender = () => {
		try {
			current.abort();
			current = new AbortController();
			failed = false;
			scope = diagnostics.start(() => appliedSequence);
			const attempt = scope;
			const signal = AbortSignal.any([props.signal, current.signal]);
			const publish = readback.start();
			const onFailure = (cause: unknown, context: DiagnosticContext) => {
				if (!signal.aborted) {
					fail(cause, context);
				}
			};
			void mountView(
				props,
				signal,
				readback.captureState,
				(state, cells) => {
					try {
						publish(state, cells);
					} catch (error) {
						onFailure(error, {
							phase: "serialization",
							component: "packages/widget/src/readback.ts",
							operation: "capture readback",
						});
					}
				},
				rerender,
				attempt,
				onFailure,
				(sequence) => {
					appliedSequence = sequence;
				},
				() => ({ readback: readback.snapshot(), diagnostics: diagnostics.snapshot() }),
			).catch((error: unknown) => {
				onFailure(error, { phase: "rendering", component: "packages/widget/src/view.ts", operation: "mount view" });
			});
		} catch (error) {
			fail(error, { phase: "rendering", component: "packages/widget/src/view.ts", operation: "restart view" });
		}
	};
	for (const event of VIEW_MODEL_CHANGE_EVENTS) {
		props.model.on(event, rerender);
	}
	props.signal.addEventListener(
		"abort",
		() => {
			current.abort();
			for (const event of VIEW_MODEL_CHANGE_EVENTS) {
				props.model.off(event, rerender);
			}
		},
		{ once: true },
	);
	rerender();
}

async function mountView(
	props: RenderProps<WidgetModel>,
	signal: AbortSignal,
	captureState: boolean,
	onState: ReturnType<ReadbackPublisher["start"]>,
	onDefinitionChange: () => void,
	diagnostics: DiagnosticScope,
	onFailure: (cause: unknown, context: DiagnosticContext) => void,
	onSequence: (sequence: number) => void,
	snapshot: () => ReadySnapshot,
): Promise<void> {
	let selection: ReturnType<typeof readSelectedCellIndexes>;
	let model: AnyWidgetModel;
	try {
		selection = readSelectedCellIndexes(props.model);
		const ref = readNotebookSessionRef(props.model);
		model = await resolveSessionModel(props, ref, signal);
		if (signal.aborted) {
			return;
		}
		if (model.get("_model_role") !== "session") {
			throw new Error("NotebookView reference does not resolve to a Notebook session");
		}
	} catch (error) {
		onFailure(error, { phase: "transport", component: "packages/widget/src/view.ts", operation: "resolve session" });
		return;
	}
	// Mount callbacks can run before the mount returns.
	let mounted: MountedNotebook | undefined = undefined;
	let publishDatasets: (() => void) | undefined = undefined;
	let sharedValues = readWireValues(model.get("_view_values"));
	let publishingInputs: WireValues | undefined;
	let lastSequence = variableUpdate(model).seq;
	onSequence(lastSequence);
	const guard =
		<Arguments extends Array<unknown>>(
			callback: (...args: Arguments) => void,
			operation: string,
			phase: DiagnosticContext["phase"] = "transport",
		) =>
		(...args: Arguments) => {
			if (signal.aborted) {
				return;
			}
			try {
				callback(...args);
			} catch (error) {
				onFailure(error, { phase, component: "packages/widget/src/view.ts", operation });
			}
		};
	const onInput = guard((name: string, value: RuntimeValue) => {
		const context: DiagnosticContext = {
			phase: "serialization",
			component: "packages/widget/src/values.ts",
			operation: "serialize browser input",
			variable: name,
		};
		let wireValue;
		try {
			wireValue = toWireValue(value);
			diagnostics.clear(context);
		} catch (error) {
			diagnostics.report(error, context);
			return;
		}
		if (!isWritableSyncedViewValue(wireValue)) {
			return;
		}
		if (Object.hasOwn(sharedValues, name) && sameWireValue(sharedValues[name], wireValue)) {
			return;
		}
		sharedValues = { ...sharedValues, [name]: wireValue };
		const previous = publishingInputs;
		publishingInputs = sharedValues;
		try {
			model.set("_view_values", sharedValues);
		} finally {
			publishingInputs = previous;
		}
		model.save_changes();
	}, "publish browser input");
	const onSharedInputs = guard(() => {
		const incoming = model.get("_view_values");
		// Skip our exact publication while accepting reentrant writes from other views.
		if (publishingInputs !== undefined && incoming === publishingInputs) {
			return;
		}
		sharedValues = readWireValues(incoming);
		mounted?.setInputs(decodeInputs(sharedValues));
	}, "apply shared inputs");
	const onTheme = guard(() => mounted?.setTheme(readNotebookTheme(model)), "apply theme", "rendering");
	const clearInputs = (names: ReadonlyArray<string>) => {
		const next = { ...sharedValues };
		for (const name of names) {
			delete next[name];
		}
		if (sameWireValue(sharedValues, next)) {
			return;
		}
		sharedValues = next;
		model.set("_view_values", next);
		model.save_changes();
	};
	const onVariables = guard(() => {
		const patch = variableUpdate(model);
		if (!mounted || patch.seq <= lastSequence) {
			return;
		}
		lastSequence = patch.seq;
		onSequence(lastSequence);
		if (!patch.kind) {
			return;
		}
		clearInputs(patch.names);
		const variables = readVariables(model, patch.names);
		if (patch.kind === "set") {
			mounted.updateVariables(variables);
		} else {
			mounted.replaceVariables(variables);
		}
	}, "apply Python variables");
	for (const event of SESSION_MODEL_CHANGE_EVENTS) {
		model.on(event, onDefinitionChange);
	}
	model.on("change:theme", onTheme);
	model.on("change:_view_values", onSharedInputs);
	model.on("change:_variable_update", onVariables);
	signal.addEventListener(
		"abort",
		() => {
			try {
				for (const event of SESSION_MODEL_CHANGE_EVENTS) {
					model.off(event, onDefinitionChange);
				}
				model.off("change:theme", onTheme);
				model.off("change:_view_values", onSharedInputs);
				model.off("change:_variable_update", onVariables);
			} catch (error) {
				diagnostics.report(error, {
					phase: "transport",
					component: "packages/widget/src/view.ts",
					operation: "unsubscribe session",
				});
			}
			try {
				mounted?.dispose();
			} catch (error) {
				diagnostics.report(error, {
					phase: "rendering",
					component: "packages/widget/src/view.ts",
					operation: "dispose view",
				});
			}
		},
		{ once: true },
	);
	mounted = mountNotebook(props.el, readNotebookSource(model), {
		...readNotebookOptions(model),
		resolveNotebook: connectNotebookSources(model, signal),
		inputs: decodeInputs(sharedValues),
		selection: selection === null ? undefined : [...selection],
		captureState,
		signal,
		onState: (state) => onState(state, mounted?.inspection?.cells),
		onInput,
		onDatasets: guard(() => publishDatasets?.(), "publish dataset metadata"),
		onDiagnostics: (errors) => diagnostics.replace("runtime", errors),
	});
	const notebook = mounted;
	publishDatasets = connectRequests(props.model, notebook, signal, {
		checkpoint: () => {
			onState(notebook.state, notebook.inspection?.cells);
			diagnostics.replace("runtime", notebook.diagnostics);
			return snapshot();
		},
		onError: (cause, operation) =>
			onFailure(cause, { phase: "transport", component: "packages/widget/src/requests.ts", operation }),
		ready: async (sequence, requestSignal) => {
			if (!captureState) {
				throw new Error("Readiness requires capture_state=True");
			}
			if (lastSequence < sequence) {
				await new Promise<void>((resolve, reject) => {
					const cleanup = () => {
						model.off("change:_variable_update", check);
						requestSignal.removeEventListener("abort", abort);
					};
					const check = () => {
						if (lastSequence >= sequence) {
							cleanup();
							resolve();
						}
					};
					const abort = () => {
						cleanup();
						reject(requestSignal.reason);
					};
					model.on("change:_variable_update", check);
					requestSignal.addEventListener("abort", abort, { once: true });
					if (requestSignal.aborted) {
						abort();
					} else {
						check();
					}
				});
			}
			await notebook.ready({ signal: requestSignal });
		},
	});
}

type VariableUpdate = {
	seq: number;
	kind: "set" | "replace" | undefined;
	names: ReadonlyArray<string>;
};

function variableUpdate(model: AnyWidgetModel): VariableUpdate {
	const value = model.get("_variable_update");
	if (!isRecord(value)) {
		return { seq: 0, kind: undefined, names: [] };
	}
	return {
		seq: isNumber(value.seq) && Number.isSafeInteger(value.seq) && value.seq >= 0 ? value.seq : 0,
		kind: value.kind === "set" || value.kind === "replace" ? value.kind : undefined,
		names: Array.isArray(value.names) ? value.names.filter(isString) : [],
	};
}

function decodeInputs(values: WireValues): Variables {
	return Object.fromEntries(
		Object.entries(values)
			.filter(([, value]) => isWritableSyncedViewValue(value))
			.map(([name, value]) => [name, reviveSyncedValue(value)]),
	);
}

function resolveSessionModel(
	props: RenderProps<WidgetModel>,
	ref: string,
	signal: AbortSignal,
): Promise<AnyWidgetModel> {
	signal.throwIfAborted();
	const lookup = Promise.resolve().then(() => {
		signal.throwIfAborted();
		return props.host.getModel<WidgetModel>(ref);
	});
	return new Promise((resolve, reject) => {
		const onAbort = () => reject(signal.reason);
		signal.addEventListener("abort", onAbort, { once: true });
		lookup.then(resolve, reject).finally(() => signal.removeEventListener("abort", onAbort));
	});
}
