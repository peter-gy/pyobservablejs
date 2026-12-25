import { GlobalWindow, PropertySymbol } from "happy-dom";
import { isObjectValue } from "@pyobservablejs/runtime/values";
import type { RuntimeValue } from "@pyobservablejs/runtime/values";
import { canvasAdapter } from "./canvas";
import { parseStandardMarkup } from "./markup";
import { host } from "./prelude";
import { fetchInterceptor, loadResourceElements } from "./resources";
import { matchStandardSelectors } from "./selectors";
import { completeWindow } from "./window";
import { createWorkerClass } from "./worker";

// Notebook Kit reads document at import time. The engine owns this DOM realm,
// while timers, fetch, and module loading come from the embedded V8 host.
// GlobalWindow shares the isolate's intrinsics instead of creating a VM context.
const window = new GlobalWindow({
	url: "https://observablehq.com/",
	width: 640,
	height: 480,
	console,
	settings: {
		enableJavaScriptEvaluation: false,
		enableImageFileLoading: true,
		disableComputedStyleRendering: true,
		canvasAdapter,
		fetch: { disableSameOriginPolicy: true, interceptor: fetchInterceptor },
		navigation: {
			disableMainFrameNavigation: true,
			disableChildFrameNavigation: true,
			disableChildPageNavigation: true,
		},
	},
});
parseStandardMarkup(window);
matchStandardSelectors(window);
completeWindow(window);
Object.assign(window, { Worker: createWorkerClass(window, host) });
loadResourceElements(window, host);
Object.assign(window, {
	postMessage(message: RuntimeValue) {
		const data = structuredClone(message);
		// Libraries that schedule work with messages check that the page sent them.
		const event = new window.MessageEvent("message", { data, origin: window.location.origin });
		Object.defineProperty(event, "source", { value: globalThis });
		setTimeout(() => window.dispatchEvent(event), 0);
	},
});

/** Host globals that give way to the DOM's own, which its elements dispatch and accept. */
const DOM_EVENTS = new Set<PropertyKey>([
	"Event",
	"EventTarget",
	"CustomEvent",
	"ErrorEvent",
	"MessageEvent",
	"ProgressEvent",
	"PromiseRejectionEvent",
	"CloseEvent",
	"addEventListener",
	"removeEventListener",
	"dispatchEvent",
]);

// Happy DOM keeps the immediate timers of Node that it needed when it loaded.
Reflect.deleteProperty(globalThis, "setImmediate");
Reflect.deleteProperty(globalThis, "clearImmediate");

/** Node's names, which make universal libraries take their Node code path. */
const NODE_NAMES = new Set<PropertyKey>(["Buffer", "global"]);

// The isolate's global object becomes the window, so a name that a script sets on
// one is visible on the other. Every other host global keeps precedence.
for (const key of Reflect.ownKeys(window)) {
	const descriptor = Object.getOwnPropertyDescriptor(window, key);
	if (descriptor && !NODE_NAMES.has(key) && (DOM_EVENTS.has(key) || !(key in globalThis))) {
		Object.defineProperty(globalThis, key, { ...descriptor, configurable: true });
	}
}
for (const name of ["window", "self", "top", "parent", "frames"]) {
	Object.defineProperty(globalThis, name, { value: globalThis, writable: true, configurable: true });
}
Object.defineProperty(window.document, PropertySymbol.defaultView, { value: globalThis, writable: true });

// Report failures that reach the isolate to the listeners of the window.
host.onFailure(({ type, error, promise }) => {
	if (promise) {
		return !globalThis.dispatchEvent(new PromiseRejectionEvent(type, { cancelable: true, promise, reason: error }));
	}
	const failure =
		error instanceof Error ? error : new Error(isObjectValue(error) ? "A script threw an object" : String(error));
	const event = new window.ErrorEvent(type, { cancelable: true, error: failure, message: failure.message });
	return !window.dispatchEvent(event);
});
