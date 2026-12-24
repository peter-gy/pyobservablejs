import { EngineResponse } from "./fetch";

type WasmSource = EngineResponse | PromiseLike<EngineResponse>;

async function moduleBytes(source: WasmSource): Promise<ArrayBuffer> {
	const response = await source;
	if (!(response instanceof EngineResponse)) {
		throw new TypeError("WebAssembly streaming requires a Response");
	}
	if (!response.ok) {
		throw new TypeError(`WebAssembly response failed with HTTP ${response.status}`);
	}
	const type = response.headers.get("content-type");
	if (type !== "application/wasm") {
		throw new TypeError(`WebAssembly response has the content type ${type}`);
	}
	return response.arrayBuffer();
}

/**
 * WebAssembly's streaming functions over the engine's `fetch`, which returns
 * complete bodies. V8's own versions abort the process, since they need a
 * callback from an embedder that streams network responses.
 */
export const wasmStreaming = {
	async compileStreaming(source: WasmSource): Promise<WebAssembly.Module> {
		return WebAssembly.compile(await moduleBytes(source));
	},
	async instantiateStreaming(
		source: WasmSource,
		imports?: WebAssembly.Imports,
	): Promise<WebAssembly.WebAssemblyInstantiatedSource> {
		return WebAssembly.instantiate(await moduleBytes(source), imports);
	},
};
