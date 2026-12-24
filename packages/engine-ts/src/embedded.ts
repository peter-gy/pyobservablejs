import type { WireRecord, WireValue } from "@pyobservablejs/protocol";
import { host } from "./prelude";

// Notebook Kit reads `document` when its modules evaluate. Dynamic imports fix
// that order regardless of how the bundler groups modules into chunks.
await import("./dom");
const [{ evaluateNotebook }, { isRecord }, { createService }] = await Promise.all([
	import("@pyobservablejs/runtime/headless"),
	import("@pyobservablejs/protocol"),
	import("./service"),
]);

const service = createService((message, buffers = []) => {
	host.send(
		JSON.stringify(message),
		buffers.map((buffer) => new Uint8Array(buffer.buffer, buffer.byteOffset, buffer.byteLength)),
	);
}, evaluateNotebook);

/** Dispatch requests in arrival order until Python closes the engine. */
async function serve(): Promise<void> {
	for (;;) {
		// oxlint-disable-next-line no-await-in-loop -- Requests arrive one at a time, in order.
		const request = await host.receive();
		if (request === null) {
			return;
		}
		const message = parseMessage(request);
		service.receive(message);
	}
}

function parseMessage(request: string): WireRecord {
	// oxlint-disable-next-line typescript/no-unsafe-assignment -- JSON holds exactly the wire types.
	const message: WireValue = JSON.parse(request);
	if (!isRecord(message)) {
		throw new TypeError("Engine request must be an object");
	}
	return message;
}

host.send(JSON.stringify({ type: "ready", protocol: 1 }), []);
try {
	await serve();
} finally {
	service.close();
}
