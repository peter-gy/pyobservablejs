import type { Experimental, Host, InitializeProps, RenderProps } from "@anywidget/types";
import type { NotebookGraph } from "@pyobservablejs/runtime";
import type { WireValue, WireValues } from "@pyobservablejs/protocol";
import createWidget from "../src";
import type { WidgetModel } from "../src/model";

export type Model = RenderProps<WidgetModel>["model"];
export type TestModel = Model & {
	saveCount(): number;
	savedReadbacks(): Array<NonNullable<WidgetModel["_readback"]>>;
	sentMessages(): Array<{ content: WireValue; buffers: Array<DataView> }>;
	receiveCustom(content: WireValue, buffers?: Array<DataView>): void;
};
type WidgetDefinition = ReturnType<typeof createWidget>;
type Readback = NonNullable<WidgetModel["_readback"]>;
type ReadbackResult = Readback["results"][string];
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
	readonly #savedReadbacks: Array<Readback> = [];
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

	savedReadbacks(): Array<Readback> {
		return this.#savedReadbacks;
	}

	save_changes(): void {
		this.#saves += 1;
		const readback = this.#state._readback;
		if (readback && this.#readbackDirty) {
			this.#savedReadbacks.push(structuredClone(readback));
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

export function createSession(initial: Partial<WidgetModel>): TestModel {
	return createModel({
		_model_role: "session",
		_attachments: {},
		_variables: {},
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

export function createNotebookFixture(initial: Partial<WidgetModel>): NotebookFixture {
	const session = createSession(initial);
	const view = createView();
	const host = createHost(new Map([["anywidget:session", session]]));
	return { session, view, host };
}

export function setVariables(model: TestModel, seq: number, kind: "set" | "replace", values: WireValues): void {
	const previous = model.get("_variables");
	model.set("_variable_update", { seq, kind, values });
	model.set("_variables", kind === "set" ? { ...previous, ...values } : values);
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

function readCellValues(model: Model): Readback["results"] {
	return readbackValue(model).results;
}

function readbackValue(model: Model): Readback {
	return (
		model.get("_readback") ?? {
			revision: 0,
			input_revision: null,
			settled_revision: null,
			pending: false,
			results: {},
			errors: [],
		}
	);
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
