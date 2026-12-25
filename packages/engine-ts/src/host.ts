import type { RuntimeValue } from "@pyobservablejs/runtime/values";

/** A request for the host's network operation. Headers are name and value pairs. */
interface HostRequest {
	method: string;
	url: string;
	headers: Array<[string, string]>;
	body: Uint8Array | null;
}

/** A complete response. `headers` alternates names and values. */
export interface HostResponse {
	status: number;
	statusText: string;
	url: string;
	headers: Array<string>;
	body: Uint8Array;
}

/** A failure that no notebook code handled. */
interface HostFailure {
	type: "error" | "unhandledrejection" | "rejectionhandled";
	error: RuntimeValue;
	promise?: Promise<RuntimeValue>;
}

interface HostBlob {
	mediaType: string;
	body: Uint8Array<ArrayBuffer>;
}

/** Workers that this isolate starts, each an isolate on its own thread. */
interface HostWorkers {
	start(url: string, module: boolean, name: string): number;
	post(id: number, value: Uint8Array): void;
	/** Resolves with the worker's next message or failure, or `null` after it stopped. */
	receive(id: number): Promise<{ value: Uint8Array | null; error: string | null } | null>;
	stop(id: number): void;
}

/** The connection of a worker isolate to the isolate that started it. */
interface HostWorkerScope {
	script(): { url: string; module: boolean; name: string };
	post(value: Uint8Array): void;
	/** Resolves with the owner's next message, or `null` after the owner stopped. */
	receive(): Promise<Uint8Array | null>;
	fail(message: string): void;
	/** Stop this isolate after the running task. */
	close(): void;
}

/** Operations the embedded V8 host installs before it evaluates the engine bundle. */
export interface EngineHost {
	send(header: string, buffers: ReadonlyArray<Uint8Array>): void;
	/** Resolves with the next JSON request, or `null` after Python closes the engine. */
	receive(): Promise<string | null>;
	/** Fetch `data:` or HTTP(S) URLs under the engine's network policy. */
	fetch(request: HostRequest): Promise<HostResponse>;
	/** `fetch` that blocks the isolate, for the synchronous loading of workers. */
	fetchSync(request: HostRequest): HostResponse;
	/** Run a classic script in the global scope. Rethrows what the script throws. */
	evaluate(source: string, url: string): void;
	/** Receive unhandled failures. A listener returns true to mark one as handled. */
	onFailure(listener: (failure: HostFailure) => boolean): void;
	/** Read a `blob:` URL that the page or one of its workers created. */
	blob(url: string): HostBlob | null;
	/** Copy a value into bytes that `deserialize` reads in any isolate. */
	serialize(value: RuntimeValue): Uint8Array;
	deserialize(bytes: Uint8Array): RuntimeValue;
	workers: HostWorkers;
	scope: HostWorkerScope;
}

declare global {
	var __pyobservablejsHost: EngineHost | undefined;
}

/** Take the host operations off the global object before notebook code can run. */
export function claimHost(): EngineHost {
	const host = globalThis.__pyobservablejsHost;
	delete globalThis.__pyobservablejsHost;
	if (!host) {
		throw new Error("The embedded engine host is unavailable");
	}
	return host;
}
