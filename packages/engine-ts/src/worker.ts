import type { GlobalWindow } from "happy-dom";
import type { RuntimeValue } from "@pyobservablejs/runtime/values";
import type { EngineHost } from "./host";

type WorkerHost = Pick<EngineHost, "workers" | "serialize" | "deserialize">;

/** `Worker` over the isolates that the host runs on their own threads. */
export function createWorkerClass(window: GlobalWindow, { workers, serialize, deserialize }: WorkerHost) {
	return class Worker extends window.EventTarget {
		onmessage: ((event: Event) => void) | null = null;
		onmessageerror: ((event: Event) => void) | null = null;
		onerror: ((event: Event) => void) | null = null;
		readonly #id: number;

		constructor(url: string | URL, options: WorkerOptions = {}) {
			super();
			const target = new URL(url, window.location.href).href;
			this.#id = workers.start(target, options.type === "module", options.name ?? "");
			void this.#listen();
		}

		async #listen(): Promise<void> {
			for (;;) {
				// oxlint-disable-next-line no-await-in-loop -- Messages arrive one at a time, in order.
				const report = await workers.receive(this.#id);
				if (report === null) {
					return;
				}
				if (report.value === null) {
					const message = report.error ?? "The worker failed";
					this.dispatchEvent(new window.ErrorEvent("error", { message, cancelable: true }));
				} else {
					this.dispatchEvent(this.#message(report.value));
				}
			}
		}

		/** The message, or the error event of a value that has no form in another isolate. */
		#message(value: Uint8Array) {
			try {
				return new window.MessageEvent("message", { data: deserialize(value) });
			} catch {
				return new window.MessageEvent("messageerror");
			}
		}

		postMessage(message: RuntimeValue, transfer?: Array<Transferable> | StructuredSerializeOptions): void {
			workers.post(this.#id, serialize(message));
			detach(transfer);
		}

		terminate(): void {
			workers.stop(this.#id);
		}
	};
}

/** Empty the buffers that a message transferred, since the receiver got a copy. */
export function detach(transfer: Array<Transferable> | StructuredSerializeOptions = []): void {
	for (const item of Array.isArray(transfer) ? transfer : (transfer.transfer ?? [])) {
		if (!(item instanceof ArrayBuffer)) {
			throw new DOMException("Workers of the embedded engine transfer only ArrayBuffer objects", "DataCloneError");
		}
		structuredClone(item, { transfer: [item] });
	}
}
