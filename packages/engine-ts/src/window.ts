import { PropertySymbol } from "happy-dom";
import type { GlobalWindow, HTMLSelectElement as Select, Node } from "happy-dom";
import { isObjectValue, isString } from "@pyobservablejs/runtime/values";
import { DrawnPath, resetCanvas } from "./canvas";
import { PageResizeObserver, VisibleIntersectionObserver } from "./observers";

const FRAME_MS = 16;

/** Add what browsers have and Happy DOM leaves out or never runs without layout. */
export function completeWindow(window: GlobalWindow): void {
	/** The event of a rejection that no code handled. */
	class RejectionEvent extends window.Event {
		readonly promise: Promise<unknown>;
		readonly reason: unknown;

		constructor(type: string, init: PromiseRejectionEventInit) {
			super(type, { cancelable: init.cancelable });
			this.promise = init.promise;
			this.reason = init.reason;
		}
	}

	Object.assign(window, {
		IntersectionObserver: VisibleIntersectionObserver,
		ResizeObserver: PageResizeObserver,
		PromiseRejectionEvent: RejectionEvent,
		Path2D: DrawnPath,
		event: undefined,
		length: 0,
		origin: window.location.origin,
		status: "",
		requestIdleCallback: (callback: IdleRequestCallback) =>
			setTimeout(() => callback({ didTimeout: false, timeRemaining: () => FRAME_MS }), 1),
		cancelIdleCallback: clearTimeout,
		FontFace: LoadedFont,
		Option: optionConstructor(window),
		// Nobody answers a dialog, so each reports that it was dismissed.
		// oxlint-disable-next-line no-console -- The engine keeps its console for failure reports.
		alert: (message = "") => console.log(message),
		confirm: () => false,
		prompt: () => null,
		// Animations advance at the rate of a display instead of as fast as the event loop turns.
		requestAnimationFrame: (callback: FrameRequestCallback) => setTimeout(() => callback(performance.now()), FRAME_MS),
		cancelAnimationFrame: clearTimeout,
	});

	nameInterfaces(window);
	Object.defineProperty(window.document, "fonts", { value: new LoadedFonts() });
	// Libraries such as KaTeX refuse to run on a page in quirks mode.
	Object.defineProperty(window.document, "compatMode", { value: "CSS1Compat" });
	replaceAccessor<SVGElement, string | CSSStyleDeclaration>(window.SVGElement.prototype, "style", (get) => ({
		get() {
			return get.call(this);
		},
		set(value) {
			this.setAttribute("style", isString(value) ? value : value.cssText);
		},
	}));
	const { setProperty } = window.CSSStyleDeclaration.prototype;
	window.CSSStyleDeclaration.prototype.setProperty = function setNullableProperty(name, value, priority) {
		setProperty.call(this, name, value ?? "", priority);
	};
	replaceAccessor<RadioNodeList, string>(window.RadioNodeList.prototype, "value", (get) => ({
		get() {
			return get.call(this);
		},
		set(value) {
			for (const input of this) {
				if (input instanceof HTMLInputElement && input.value === String(value)) {
					input.checked = true;
					return;
				}
			}
		},
	}));
	// Happy DOM keeps both from before the last selection.
	replaceAccessor<HTMLSelectElement, number>(window.HTMLSelectElement.prototype, "selectedIndex", (_get, set) => ({
		get() {
			return Array.from(this.options).findIndex((option) => option.selected);
		},
		set,
	}));
	replaceAccessor<Select, object>(window.HTMLSelectElement.prototype, "selectedOptions", (_get, set) => ({
		get() {
			const selected = () => Array.from(this.options).filter((option) => option.selected);
			return new window.HTMLCollection(PropertySymbol.illegalConstructor, selected);
		},
		set,
	}));
	replaceAccessor<HTMLInputElement, string>(window.HTMLInputElement.prototype, "value", (get, set) => ({
		get() {
			const value = get.call(this);
			return this.type === "range" ? rangeValue(this, value) : value;
		},
		set,
	}));
	for (const name of ["submit", "reset"] as const) {
		const method = window.HTMLFormElement.prototype[name];
		// A control with the name of a form's method takes its place.
		Object.defineProperty(window.HTMLFormElement.prototype, name, {
			get(this: HTMLFormElement) {
				return this.elements.namedItem(name) ?? method;
			},
			configurable: true,
		});
	}
	for (const name of ["width", "height"]) {
		replaceAccessor<HTMLCanvasElement, number>(window.HTMLCanvasElement.prototype, name, (get, set) => ({
			get() {
				return get.call(this);
			},
			set(value) {
				set.call(this, value);
				resetCanvas(this);
			},
		}));
	}
	for (const [name, test] of [
		["badInput", isNotNumeric],
		["stepMismatch", isBetweenSteps],
	] as const) {
		replaceAccessor<ValidityState & { element: HTMLInputElement }, boolean>(
			window.ValidityState.prototype,
			name,
			(_get, set) => ({
				get() {
					return test(this.element);
				},
				set,
			}),
		);
	}
	Object.assign(window.SVGTransformList.prototype, { consolidate });
	orderSiblingsInConstantTime(window.Node.prototype);
}

/** Give each interface its own name, which the bundle shortened and objects report as their type. */
function nameInterfaces(window: GlobalWindow): void {
	const named = new Set<object>();
	for (const [key, value] of Object.entries(Object.getOwnPropertyDescriptors(window))) {
		const type: unknown = value.value;
		const shared = Object.getOwnPropertyDescriptor(globalThis, key)?.value === type;
		if (
			shared ||
			!/^[A-Z]/.test(key) ||
			typeof type !== "function" ||
			!isObjectValue(type.prototype) ||
			named.has(type)
		) {
			continue;
		}
		named.add(type);
		Object.defineProperty(type, "name", { value: key, configurable: true });
		Object.defineProperty(type.prototype, Symbol.toStringTag, { value: key, configurable: true });
	}
}

/** `new Option(text, value)`, which creates a choice of a select element. */
function optionConstructor(window: GlobalWindow) {
	return function Option(text = "", value?: string, defaultSelected = false, selected = false) {
		const option = window.document.createElement("option");
		option.text = text;
		if (value !== undefined) {
			option.value = value;
		}
		option.toggleAttribute("selected", defaultSelected);
		option.selected = selected;
		return option;
	};
}

/** A font face, which counts as loaded because the engine draws no text. */
class LoadedFont {
	readonly family: string;
	readonly status = "loaded";

	constructor(family: string) {
		this.family = family;
	}

	get loaded(): Promise<this> {
		return this.load();
	}

	load(): Promise<this> {
		return Promise.resolve(this);
	}
}

class LoadedFonts extends Set<LoadedFont> {
	readonly status = "loaded";
	readonly ready = Promise.resolve(this);
	readonly check = () => true;
	readonly load = () => Promise.resolve([...this]);
}

/** Merge a transform list into its product, as D3 does to interpolate one. */
function consolidate(this: SVGTransformList): SVGTransform | null {
	const items = Array.from({ length: this.numberOfItems }, (_, index) => this.getItem(index));
	const [first] = items;
	if (!first) {
		return null;
	}
	const matrix = items.map((item) => item.matrix).reduce((product, next) => product.multiply(next));
	first.setMatrix(matrix);
	return this.initialize(first);
}

/**
 * Happy DOM walks the common ancestor's subtree to compare two positions. D3
 * compares each pair of neighbors when it joins data, so siblings use their index
 * instead, starting from the last one found.
 */
function orderSiblingsInConstantTime(prototype: Node): void {
	const compare = prototype.compareDocumentPosition;
	let hint = 0;
	const indexOf = (nodes: ReadonlyArray<Node>, node: Node) => {
		const near = [hint, hint - 1, hint + 1].find((index) => nodes[index] === node);
		const index = near ?? nodes.indexOf(node);
		hint = Math.max(0, index);
		return index;
	};
	prototype.compareDocumentPosition = function compareDocumentPosition(this: Node, other: Node): number {
		const parent = this[PropertySymbol.parentNode];
		if (this !== other && parent && parent === other[PropertySymbol.parentNode]) {
			const nodes = parent[PropertySymbol.nodeArray];
			const [second, first] = [indexOf(nodes, other), indexOf(nodes, this)];
			if (first >= 0 && second >= 0) {
				return first < second ? this.DOCUMENT_POSITION_FOLLOWING : this.DOCUMENT_POSITION_PRECEDING;
			}
		}
		return compare.call(this, other);
	};
}

/** The value that a range input takes for any text: inside its limits and on a step. */
function rangeValue({ min, max, step }: HTMLInputElement, value: string): string {
	const low = finiteNumber(min, 0);
	const high = Math.max(low, finiteNumber(max, 100));
	const number = Math.min(high, Math.max(low, finiteNumber(value, (low + high) / 2)));
	if (step === "any") {
		return Number(value) === number && value !== "" ? value : String(number);
	}
	const size = finiteNumber(step, 1) || 1;
	const steps = Math.min(Math.round((number - low) / size), Math.floor((high - low) / size + 1e-9));
	const decimals = Math.max(decimalPlaces(size), decimalPlaces(low));
	return String(Number((low + steps * size).toFixed(Math.min(decimals, 100))));
}

function decimalPlaces(value: number): number {
	const [digits = "", exponent = "0"] = String(value).split("e");
	return Math.max(0, (digits.split(".")[1]?.length ?? 0) - Number(exponent));
}

function finiteNumber(text: string, fallback: number): number {
	return text && Number.isFinite(Number(text)) ? Number(text) : fallback;
}

/** Whether a number input holds text that is no number. Exponents are numbers. */
function isNotNumeric({ type, value }: HTMLInputElement): boolean {
	return (type === "number" || type === "range") && value !== "" && !Number.isFinite(Number(value));
}

/** Whether a number is off the steps that start at `min`, apart from rounding in its last digits. */
function isBetweenSteps({ type, value, min, step }: HTMLInputElement): boolean {
	if ((type !== "number" && type !== "range") || step === "any" || !value) {
		return false;
	}
	const steps = (Number(value) - (Number(min) || 0)) / (Number(step) || 1);
	return Math.abs(steps - Math.round(steps)) > 1e-6;
}

type Accessor<Target, Value> = {
	get(this: Target): Value;
	set(this: Target, value: Value): void;
};

function replaceAccessor<Target extends object, Value>(
	prototype: object,
	name: string,
	replace: (get: () => Value, set: (value: Value) => void) => Accessor<Target, Value> & ThisType<Target>,
): void {
	const { get, set } = Object.getOwnPropertyDescriptor(prototype, name) ?? {};
	if (!get) {
		throw new Error(`Happy DOM defines no ${name} accessor`);
	}
	Object.defineProperty(prototype, name, { ...replace(get, set ?? (() => {})), configurable: true, enumerable: true });
}
