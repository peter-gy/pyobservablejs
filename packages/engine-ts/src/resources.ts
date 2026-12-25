import { HTMLElement, PropertySymbol } from "happy-dom";
import type { GlobalWindow, HTMLScriptElement, IFetchInterceptor } from "happy-dom";
import type { EngineHost } from "./host";

const JAVASCRIPT_TYPE = /^(?:(?:text|application)\/(?:x-)?(?:java|ecma)script)?$/i;

/** Serve the requests of images and `XMLHttpRequest` with the engine's `fetch` and its network policy. */
export const fetchInterceptor: IFetchInterceptor = {
	async beforeAsyncRequest({ request, window }) {
		const { method, url } = request;
		const response = await fetch(url, {
			method,
			headers: [...request.headers],
			body: method === "GET" || method === "HEAD" ? null : await request.arrayBuffer(),
		});
		const { status, statusText, headers } = response;
		const body = await response.arrayBuffer();
		const result = new window.Response(body.byteLength ? body : null, { status, statusText, headers: [...headers] });
		return Object.assign(result, { url: response.url });
	},
};

/**
 * Run scripts and complete stylesheets that enter the document. Scripts run as
 * scripts of the isolate, so their top-level names are global. Stylesheets only
 * report that they loaded, since the engine renders nothing.
 */
export function loadResourceElements(window: GlobalWindow, host: Pick<EngineHost, "evaluate">): void {
	const started = new WeakSet<HTMLElement>();
	const complete = (element: HTMLElement, type: "load" | "error") => {
		element.dispatchEvent(new window.Event(type));
	};

	const runScript = async (script: HTMLScriptElement): Promise<void> => {
		const { type } = script;
		const source = script.getAttribute("src");
		const url = source === null ? window.location.href : new URL(source, window.location.href).href;
		if (type === "module") {
			await import(/* @vite-ignore */ source === null ? moduleUrl(script.text) : url);
		} else {
			const code = source === null ? script.text : await scriptText(url);
			const { document } = window;
			document[PropertySymbol.currentScript] = script;
			try {
				host.evaluate(code, url);
			} catch (error) {
				// A page learns nothing about failures inside scripts of another origin.
				if (source === null) {
					reportError(error);
				} else {
					// oxlint-disable-next-line no-console -- The engine keeps its console for failure reports.
					console.error(error);
				}
			} finally {
				document[PropertySymbol.currentScript] = null;
			}
		}
		if (source !== null) {
			complete(script, "load");
		}
	};

	// Scripts of parsed HTML never run, and neither do their copies.
	const { prototype } = window.HTMLScriptElement;
	const cloneNode = prototype[PropertySymbol.cloneNode];
	prototype[PropertySymbol.cloneNode] = function cloneScript(deep) {
		const copy = cloneNode.call(this, deep);
		copy[PropertySymbol.disableEvaluation] = this[PropertySymbol.disableEvaluation];
		return copy;
	};
	interceptElement(window.HTMLScriptElement, "src", (script) => {
		const ready = script.hasAttribute("src") || script.text !== "";
		const runs = script.type === "module" || JAVASCRIPT_TYPE.test(script.type);
		if (!ready || !runs || script[PropertySymbol.disableEvaluation] || started.has(script)) {
			return;
		}
		started.add(script);
		runScript(script).catch((error: unknown) => {
			// oxlint-disable-next-line no-console -- The engine keeps its console for failure reports.
			console.error(error);
			complete(script, "error");
		});
	});
	deferImageEvents(window);
	interceptElement(window.HTMLLinkElement, "href", (link) => {
		if (link.hasAttribute("href") && /\b(?:stylesheet|preload|modulepreload)\b/i.test(link.rel)) {
			setTimeout(complete, 0, link, "load");
		}
	});
}

/** Happy DOM loads a data URL while a script sets it. Pages hear of it after the script. */
function deferImageEvents(window: GlobalWindow): void {
	const { prototype } = window.HTMLImageElement;
	const setAttribute = prototype[PropertySymbol.onSetAttribute];
	const { dispatchEvent } = prototype;
	const loading = new WeakSet<HTMLElement>();
	prototype[PropertySymbol.onSetAttribute] = function setSource(...change) {
		loading.add(this);
		try {
			setAttribute.apply(this, change);
		} finally {
			loading.delete(this);
		}
	};
	prototype.dispatchEvent = function dispatchAfterScript(event) {
		if (!loading.has(this)) {
			return dispatchEvent.call(this, event);
		}
		setTimeout(() => dispatchEvent.call(this, event), 0);
		return true;
	};
}

/** Call `connect` when an element enters the document or changes its URL there, instead of Happy DOM's loader. */
function interceptElement<Kind extends HTMLElement>(
	type: { prototype: Kind },
	urlAttribute: string,
	connect: (element: Kind) => void,
): void {
	const base = HTMLElement.prototype;
	Object.assign(type.prototype, {
		[PropertySymbol.connectedToDocument](this: Kind) {
			base[PropertySymbol.connectedToDocument].call(this);
			connect(this);
		},
		[PropertySymbol.onSetAttribute](
			this: Kind,
			...change: Parameters<HTMLElement[typeof PropertySymbol.onSetAttribute]>
		) {
			base[PropertySymbol.onSetAttribute].call(this, ...change);
			if (change[0].name === urlAttribute && this.isConnected) {
				connect(this);
			}
		},
	});
}

async function scriptText(url: string): Promise<string> {
	const response = await fetch(url);
	if (!response.ok) {
		throw new Error(`Unable to load script ${url}: HTTP ${response.status}`);
	}
	return response.text();
}

function moduleUrl(source: string): string {
	return `data:text/javascript;charset=utf-8,${encodeURIComponent(source)}`;
}
