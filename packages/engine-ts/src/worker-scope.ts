import { isString, runtimeValue } from "@pyobservablejs/runtime/values";
import type { RuntimeValue } from "@pyobservablejs/runtime/values";
import { blobResponse } from "./fetch";
import type { HostResponse } from "./host";
import { host } from "./prelude";
import { detach } from "./worker";

const { scope, serialize, deserialize } = host;
const { url: scriptUrl, module, name } = scope.script();

function loadSync(method: string, url: string, headers: Array<[string, string]>, body: Uint8Array | null) {
	if (url.startsWith("blob:")) {
		const range = headers.find(([header]) => header.toLowerCase() === "range")?.[1] ?? null;
		return blobResponse(host, method, url, range);
	}
	return host.fetchSync({ method, url, headers, body });
}

function runScript(url: string): void {
	const target = new URL(url, scriptUrl.startsWith("blob:") ? undefined : scriptUrl).href;
	const { status, body } = loadSync("GET", target, [], null);
	if (status < 200 || status >= 300) {
		throw new DOMException(`Unable to load script ${target}: HTTP ${status}`, "NetworkError");
	}
	host.evaluate(new TextDecoder().decode(body), target);
}

/** The requests that libraries make in workers, where a synchronous one may block. */
class WorkerXMLHttpRequest extends EventTarget {
	static readonly DONE = 4;
	readyState = 0;
	responseType: XMLHttpRequestResponseType = "";
	timeout = 0;
	withCredentials = false;
	onload: ((event: Event) => void) | null = null;
	onerror: ((event: Event) => void) | null = null;
	onreadystatechange: ((event: Event) => void) | null = null;
	#request = { method: "GET", url: "", async: true };
	#headers: Array<[string, string]> = [];
	#response: HostResponse | null = null;

	open(method: string, url: string | URL, async = true): void {
		const base = scriptUrl.startsWith("blob:") ? undefined : scriptUrl;
		this.#request = { method: method.toUpperCase(), url: new URL(url, base).href, async };
		this.#headers = [];
		this.#response = null;
		this.readyState = 1;
	}

	setRequestHeader(header: string, value: string): void {
		this.#headers.push([header, value]);
	}

	overrideMimeType(): void {}

	send(body: string | BufferSource | null = null): void {
		const { method, url, async } = this.#request;
		const payload = isString(body) ? new TextEncoder().encode(body) : body && viewBytes(body);
		const load = () => {
			this.#response = loadSync(method, url, this.#headers, payload);
			this.readyState = WorkerXMLHttpRequest.DONE;
		};
		if (!async) {
			load();
			return;
		}
		setTimeout(() => {
			let type = "load";
			try {
				load();
			} catch {
				type = "error";
			}
			const event = new Event(type);
			this.onreadystatechange?.(new Event("readystatechange"));
			(type === "load" ? this.onload : this.onerror)?.call(this, event);
			this.dispatchEvent(event);
		}, 0);
	}

	abort(): void {
		this.#response = null;
	}

	getResponseHeader(header: string): string | null {
		const headers = this.#response?.headers ?? [];
		const index = headers.findIndex((value, position) => position % 2 === 0 && value === header.toLowerCase());
		return index === -1 ? null : headers[index + 1];
	}

	getAllResponseHeaders(): string {
		const headers = this.#response?.headers ?? [];
		return headers.map((value, index) => (index % 2 === 0 ? `${value}: ` : `${value}\r\n`)).join("");
	}

	get status(): number {
		return this.#response?.status ?? 0;
	}

	get statusText(): string {
		return this.#response?.statusText ?? "";
	}

	get responseURL(): string {
		return this.#response?.url ?? "";
	}

	get responseText(): string {
		return this.#response ? new TextDecoder().decode(this.#response.body) : "";
	}

	get response(): RuntimeValue {
		if (this.#response === null) {
			return null;
		}
		const { body } = this.#response;
		switch (this.responseType) {
			case "arraybuffer":
				return body.slice().buffer;
			case "blob":
				return new Blob([body.slice()], { type: this.getResponseHeader("content-type") ?? "" });
			case "json":
				return runtimeValue(JSON.parse(this.responseText));
			default:
				return this.responseText;
		}
	}
}

function viewBytes(source: BufferSource): Uint8Array {
	return ArrayBuffer.isView(source)
		? new Uint8Array(source.buffer, source.byteOffset, source.byteLength)
		: new Uint8Array(source);
}

type MessageHandler = ((event: MessageEvent) => void) | null;
const handlers: { onmessage: MessageHandler; onmessageerror: MessageHandler } = {
	onmessage: null,
	onmessageerror: null,
};

/** The message, or the error event of a value that has no form in another isolate. */
function messageEvent(bytes: Uint8Array): MessageEvent {
	try {
		return new MessageEvent("message", { data: deserialize(bytes) });
	} catch {
		return new MessageEvent("messageerror");
	}
}

Object.assign(globalThis, {
	name,
	XMLHttpRequest: WorkerXMLHttpRequest,
	postMessage(message: RuntimeValue, transfer?: Array<Transferable> | StructuredSerializeOptions) {
		scope.post(serialize(message));
		detach(transfer);
	},
	importScripts(...urls: Array<string>) {
		urls.forEach(runScript);
	},
	close: () => scope.close(),
});
/** Marks the global scope as a dedicated worker, which libraries test for. */
class WorkerGlobalScope extends EventTarget {
	static [Symbol.hasInstance](value: unknown): boolean {
		return value === globalThis;
	}
}
Object.assign(globalThis, { WorkerGlobalScope, DedicatedWorkerGlobalScope: WorkerGlobalScope });
Object.defineProperties(globalThis, {
	location: { value: new URL(scriptUrl), configurable: true },
	navigator: {
		value: { userAgent: "Mozilla/5.0 (X11; Linux x64) pyobservablejs", hardwareConcurrency: 1, language: "en-US" },
		configurable: true,
	},
	...Object.fromEntries(
		(["onmessage", "onmessageerror"] as const).map((name) => [
			name,
			{
				get: () => handlers[name],
				set(listener: MessageHandler) {
					handlers[name] = listener;
				},
				configurable: true,
			},
		]),
	),
});

const fail = (error: unknown) => scope.fail(error instanceof Error ? `${error.name}: ${error.message}` : String(error));
host.onFailure(({ error }) => {
	fail(error);
	return true;
});

try {
	if (module) {
		await import(/* @vite-ignore */ scriptUrl);
	} else {
		runScript(scriptUrl);
	}
} catch (error) {
	fail(error);
}
for (;;) {
	// oxlint-disable-next-line no-await-in-loop -- Messages arrive one at a time, in order.
	const bytes = await scope.receive();
	if (bytes === null) {
		break;
	}
	const event = messageEvent(bytes);
	try {
		(event.type === "message" ? handlers.onmessage : handlers.onmessageerror)?.(event);
	} catch (error) {
		reportError(error);
	}
	globalThis.dispatchEvent(event);
}
