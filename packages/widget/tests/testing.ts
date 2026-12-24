import type { Experimental, Host, InitializeProps, RenderProps } from "@anywidget/types";
import type { NotebookGraph } from "@pyobservablejs/runtime";
import type { WireReadback, WireValue, WireValues } from "@pyobservablejs/protocol";
import createWidget from "../src";
import { resultKey, variableKey } from "../src/model";
import type { WidgetModel } from "../src/model";

export type Model = RenderProps<WidgetModel>["model"];
export type TestModel = Model & {
	saveCount(): number;
	savedReadbacks(): Array<WireReadback>;
	sentMessages(): Array<{ content: WireValue; buffers: Array<DataView> }>;
	receiveCustom(content: WireValue, buffers?: Array<DataView>): void;
};
type WidgetDefinition = ReturnType<typeof createWidget>;
type ReadbackResult = WireReadback["results"][string];
type Listener = (...arguments_: Array<never>) => void;

const experimental: Experimental = {
	async invoke<T>(): Promise<[T, Array<DataView>]> {
		throw new Error("Unexpected experimental invocation");
	},
};

const definitions = new WeakMap<Model, WidgetDefinition>();

function definitionFor(model: Model): WidgetDefinition {
	let definition = definitions.get(model);
	if (definition) {
		return definition;
	}
	definition = createWidget();
	definitions.set(model, definition);
	definition.initialize(initializeProps(model, new AbortController().signal));
	return definition;
}

export const widget = {
	render(props: RenderProps<WidgetModel>) {
		definitionFor(props.model).render(props);
	},
};

function createModel(initial: Partial<WidgetModel>): TestModel {
	return new TestWidgetModel(initial);
}

class TestWidgetModel implements TestModel {
	readonly widget_manager: Model["widget_manager"] = {
		async get_model() {
			throw new Error("Unexpected widget-manager model lookup");
		},
	};

	readonly #state: WidgetModel;
	readonly #listeners = new Map<string, Set<Listener>>();
	readonly #savedReadbacks: Array<WireReadback> = [];
	readonly #messages: Array<{ content: WireValue; buffers: Array<DataView> }> = [];
	#saves = 0;
	#readbackDirty = false;

	constructor(initial: Partial<WidgetModel>) {
		this.#state = { ...initial };
	}

	get<Key extends keyof WidgetModel>(name: Key): WidgetModel[Key] {
		return this.#state[name];
	}

	set<Key extends keyof WidgetModel>(name: Key, value: WidgetModel[Key]): void {
		this.#state[name] = value;
		if (name === "_readback") {
			this.#readbackDirty = true;
		}
		for (const listener of this.#listeners.get(`change:${name}`) ?? []) {
			listener();
		}
	}

	saveCount(): number {
		return this.#saves;
	}

	savedReadbacks(): Array<WireReadback> {
		return this.#savedReadbacks;
	}

	save_changes(): void {
		this.#saves += 1;
		if (this.#readbackDirty) {
			this.#savedReadbacks.push(structuredClone(readbackValue(this)));
		}
		this.#readbackDirty = false;
	}

	on(eventName: "msg:custom", callback: (message: WireValue, buffers: Array<DataView>) => void): void;
	on(eventName: `change:${string}`, callback: () => void): void;
	on(eventName: string, callback: Listener): void;
	on(eventName: string, callback: Listener): void {
		const callbacks = this.#listeners.get(eventName) ?? new Set();
		callbacks.add(callback);
		this.#listeners.set(eventName, callbacks);
	}

	off(eventName?: string | null, callback?: Listener | null): void {
		if (eventName === null || eventName === undefined) {
			this.#listeners.clear();
			return;
		}
		if (callback === null || callback === undefined) {
			this.#listeners.delete(eventName);
			return;
		}
		this.#listeners.get(eventName)?.delete(callback);
	}

	send(content: WireValue, _callbacks?: Parameters<Model["send"]>[1], buffers: Array<DataView> = []): void {
		this.#messages.push({ content, buffers });
	}

	sentMessages(): Array<{ content: WireValue; buffers: Array<DataView> }> {
		return this.#messages;
	}

	receiveCustom(content: WireValue, buffers: Array<DataView> = []): void {
		for (const listener of this.#listeners.get("msg:custom") ?? []) {
			// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The msg:custom overload registers this signature.
			const receive = listener as (content: WireValue, buffers: Array<DataView>) => void;
			receive(content, buffers);
		}
	}
}

export type TestHost = Host & {
	modelLookups: Array<string>;
};

export function createHost(models: ReadonlyMap<string, Model | Promise<Model>>): TestHost {
	const modelLookups: Array<string> = [];
	const resolve = async (ref: string): Promise<Model> => {
		const model = models.get(ref);
		if (!model) {
			throw new Error(`Unknown widget model ${ref}`);
		}
		return await model;
	};
	const host: TestHost = {
		modelLookups,
		getModel: async (ref: string) => {
			modelLookups.push(ref);
			// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The registry holds the models that the widget requests.
			return (await resolve(ref)) as never;
		},
		getWidget: async (ref: string) => {
			throw new Error(`Unexpected reverse widget lookup ${ref}`);
		},
	};
	return host;
}

type SessionFields = Partial<WidgetModel> & { variables?: WireValues };

/** The model fields that carry Python variables. */
function variableFields(variables: WireValues): Partial<WidgetModel> {
	return {
		_variable_names: Object.keys(variables),
		...Object.fromEntries(Object.entries(variables).map(([name, value]) => [variableKey(name), value])),
	};
}

export function createSession({ variables = {}, ...initial }: SessionFields): TestModel {
	return createModel({
		_model_role: "session",
		_attachments: {},
		...variableFields(variables),
		_view_values: {},
		_options: {},
		...initial,
	});
}

export function createView(ref = "anywidget:session", cellIndexes: Array<number> | null = null): TestModel {
	return createModel({
		_session: ref,
		_cell_indexes: cellIndexes,
		_readback: {
			publisher: "",
			revision: 0,
			input_revision: null,
			settled_revision: null,
			pending: false,
			results: {},
			errors: [],
		},
	});
}

export interface NotebookFixture {
	session: TestModel;
	view: TestModel;
	host: TestHost;
}

export function createNotebookFixture(initial: SessionFields): NotebookFixture {
	const session = createSession(initial);
	const view = createView();
	const host = createHost(new Map([["anywidget:session", session]]));
	return { session, view, host };
}

/** Deliver a Python change as the session does: values first, then the update that names them. */
export function setVariables(model: TestModel, seq: number, kind: "set" | "replace", values: WireValues): void {
	const names = Object.keys(values);
	for (const [name, value] of Object.entries(values)) {
		model.set(variableKey(name), value);
	}
	const previous = kind === "set" ? (model.get("_variable_names") ?? []) : [];
	model.set("_variable_names", [...new Set([...previous, ...names])]);
	model.set("_variable_update", { seq, kind, names });
}

export function setRange(input: HTMLInputElement, value: number): void {
	input.value = String(value);
	input.dispatchEvent(new Event("input", { bubbles: true }));
	input.dispatchEvent(new Event("change", { bubbles: true }));
}

export function renderProps<State extends WidgetModel>(
	model: RenderProps<State>["model"],
	el: HTMLElement,
	signal: AbortSignal,
	host: Host = createHost(new Map()),
): RenderProps<State> {
	return { model, el, signal, host, experimental };
}

export function initializeProps<State extends WidgetModel>(
	model: InitializeProps<State>["model"],
	signal: AbortSignal,
): InitializeProps<State> {
	return { model, signal, experimental };
}

export function variableValue(model: Model, name: string): WireValue | undefined {
	const owners = cellRecords(model).filter((record) => record.rendered && Object.hasOwn(record.values, name));
	return owners.length === 1 ? owners[0]?.values[name] : undefined;
}

export type CellRecord = {
	rendered: boolean;
	names: Array<string>;
	values: WireValues;
	revision: number;
	status: "pending" | "success" | "error";
	errors: ReadbackResult["errors"];
};

export function cellRecord(model: Model, index: number): CellRecord | undefined {
	return readCellRecord(readCellValues(model)[String(index)]);
}

function cellRecords(model: Model): Array<CellRecord> {
	return Object.values(readCellValues(model)).flatMap((value) => {
		const record = readCellRecord(value);
		return record ? [record] : [];
	});
}

export function graphValue(model: Model): NotebookGraph | undefined {
	const inspection = model.get("_inspection");
	return inspection && "value" in inspection ? inspection.value?.graph : undefined;
}

export function hasRendered(model: Model): boolean {
	const readback = readbackValue(model);
	return readback.input_revision !== null && readback.settled_revision === readback.input_revision && !readback.pending;
}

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

export function composedText(el: HTMLElement, value: string): HTMLElement | undefined {
	const matches = Array.from(el.querySelectorAll<HTMLElement>("*")).filter((item) => {
		if (isHidden(item) || item.getAttribute("role") === "alert" || item.textContent?.trim() !== value) {
			return false;
		}
		return !Array.from(item.children).some((child) => child.textContent?.trim() === value);
	});
	if (matches.length === 0) {
		return undefined;
	}
	if (matches.length > 1) {
		throw new Error(`Expected one visible output with ${value}, found ${matches.length}`);
	}
	return matches[0];
}

export function alertText(el: HTMLElement): string | undefined {
	const alerts = Array.from(el.querySelectorAll<HTMLElement>("[role='alert']")).filter((alert) => !isHidden(alert));
	if (alerts.length === 0) {
		return undefined;
	}
	if (alerts.length > 1) {
		throw new Error(`Expected one alert, found ${alerts.length}`);
	}
	return alerts[0]?.textContent?.trim() || undefined;
}

function isHidden(item: HTMLElement): boolean {
	return item.closest("[hidden], [aria-hidden='true']") !== null;
}

function readCellValues(model: Model): WireReadback["results"] {
	return readbackValue(model).results;
}

/** The published state, joined from the fields that carry it. */
export function readbackValue(model: Model): WireReadback {
	const readback = model.get("_readback");
	if (!readback) {
		return { revision: 0, input_revision: null, settled_revision: null, pending: false, results: {}, errors: [] };
	}
	const { publisher, results: versions, ...state } = readback;
	const results = Object.entries(versions).map(([index, version]) => {
		const { version: published, publisher: source, ...result } = model.get(resultKey(index)) ?? {};
		if (published !== version || source !== publisher) {
			throw new Error(`Readback names version ${version} of cell ${index}, which has version ${published}`);
		}
		// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- A matching version means that the result exists.
		return [index, result as ReadbackResult] as const;
	});
	return { ...state, results: Object.fromEntries(results) };
}

function readCellRecord(record: ReadbackResult | undefined): CellRecord | undefined {
	if (!record) {
		return undefined;
	}
	return {
		rendered: record.status !== "pending",
		names: Object.keys(record.values),
		values: record.values,
		revision: record.revision,
		status: record.status,
		errors: record.errors,
	};
}
