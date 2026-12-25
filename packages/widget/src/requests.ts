import { createDiagnostic } from "@pyobservablejs/runtime";
import type { Diagnostic, MountedNotebook } from "@pyobservablejs/runtime";
import { isNumber, isString } from "@pyobservablejs/runtime/values";
import { answerRead, discoverBefore, isRecord } from "@pyobservablejs/protocol";
import type { WireValue } from "@pyobservablejs/protocol";
import type { AnyWidgetModel, WireDiagnostics } from "./model";
import type { ReadbackFields } from "./readback";

type NotebookAccess = Pick<MountedNotebook, "datasets" | "read" | "discover" | "diagnostics">;
export type ReadySnapshot = { readback: ReadbackFields; diagnostics: WireDiagnostics };
type ResponseBody =
	| {
			result:
				| (ReadySnapshot & { ready: true })
				| Awaited<ReturnType<NotebookAccess["discover"]>>
				| Awaited<ReturnType<typeof answerRead>>["result"];
	  }
	| { error: Diagnostic; diagnostics?: WireDiagnostics };
type Request = {
	id: string;
	generation: string;
	params: Record<string, WireValue | undefined>;
};

const envelope = { kind: "observablejs:access", protocol: 1 } as const;

export function connectRequests(
	model: AnyWidgetModel,
	notebook: NotebookAccess,
	signal: AbortSignal,
	options?: {
		onError(cause: unknown, operation: string): void;
		ready(sequence: number, signal: AbortSignal): Promise<void>;
		checkpoint(): ReadySnapshot;
	},
): () => void {
	if (signal.aborted) {
		return () => {};
	}
	const generation = crypto.getRandomValues(new Uint32Array(4)).join("-");
	const pending = new Map<string, AbortController>();
	const publishDatasets = () => {
		if (signal.aborted) {
			return;
		}
		try {
			if (model.get("_generation") !== generation) {
				return;
			}
			model.set("_datasets", { generation, values: notebook.datasets });
			model.save_changes();
		} catch (error) {
			options?.onError(error, "publish dataset metadata");
		}
	};
	const respond = (request: Request, body: ResponseBody, buffers: Array<DataView> = []) => {
		try {
			model.send(
				{ ...envelope, type: "response", id: request.id, generation: request.generation, ...body },
				undefined,
				buffers,
			);
		} catch (error) {
			options?.onError(error, "send response");
		}
	};
	const execute = async (request: Request, controller: AbortController) => {
		const phase: Diagnostic["phase"] = "transport";
		const operation = request.params.operation === "ready" ? "wait for view" : "read value";
		const active = () => !signal.aborted && !controller.signal.aborted && pending.get(request.id) === controller;
		try {
			if (request.params.operation === "ready") {
				if (!options?.ready) {
					throw new Error("View readiness is unavailable");
				}
				await options.ready(readSequence(request.params.sequence), AbortSignal.any([signal, controller.signal]));
				if (!active()) {
					return;
				}
				const snapshot = options.checkpoint();
				if (active()) {
					respond(request, { result: { ready: true, ...snapshot } });
				}
				return;
			}

			const reading = AbortSignal.any([signal, controller.signal]);
			if (request.params.operation === "discover") {
				const catalog = await discoverBefore(notebook, request.params.deadline, reading);
				if (active()) {
					respond(request, { result: catalog });
				}
				return;
			}
			const { result, buffers } = await answerRead(notebook, request.params, reading, "widget");
			if (!active()) {
				return;
			}
			respond(request, { result }, buffers);
		} catch (error) {
			if (active()) {
				const response: ResponseBody = {
					error: createDiagnostic(error, {
						origin: "widget",
						phase,
						component: "packages/widget/src/requests.ts",
						operation,
					}),
				};
				if (request.params.operation === "ready" && options) {
					response.diagnostics = options.checkpoint().diagnostics;
				}
				if (active()) {
					respond(request, response);
				}
			}
		} finally {
			if (pending.get(request.id) === controller) {
				pending.delete(request.id);
			}
		}
	};
	const receive = (message: WireValue) => {
		if (!isRecord(message) || message.kind !== envelope.kind || message.protocol !== envelope.protocol) {
			return;
		}

		if (!isString(message.id) || !message.id || !isString(message.generation)) {
			return;
		}
		if (message.type === "cancel") {
			if (message.generation !== generation) {
				return;
			}
			const controller = pending.get(message.id);
			pending.delete(message.id);
			controller?.abort(new DOMException("Notebook request cancelled", "AbortError"));
			return;
		}
		// Custom messages reach every frontend sharing this widget model.
		if (message.type !== "request" || message.generation !== generation) {
			return;
		}
		const request: Request = {
			id: message.id,
			generation: message.generation,
			params: isRecord(message.params) ? message.params : {},
		};
		if (pending.has(request.id)) {
			return;
		}
		const controller = new AbortController();
		pending.set(request.id, controller);
		void execute(request, controller).catch((error: unknown) => options?.onError(error, "handle request"));
	};
	model.on("msg:custom", receive);
	signal.addEventListener(
		"abort",
		() => {
			try {
				model.off("msg:custom", receive);
				for (const controller of pending.values()) {
					controller.abort(signal.reason);
				}
				pending.clear();
				let changed = false;
				if (model.get("_generation") === generation) {
					model.set("_generation", "");
					changed = true;
				}
				if (model.get("_datasets")?.generation === generation) {
					model.set("_datasets", {});
					changed = true;
				}
				if (changed) {
					model.save_changes();
				}
			} catch (error) {
				options?.onError(error, "close request channel");
			}
		},
		{ once: true },
	);
	try {
		model.set("_generation", generation);
		model.set("_datasets", { generation, values: notebook.datasets });
		model.save_changes();
	} catch (error) {
		if (!options) {
			throw error;
		}
		options.onError(error, "publish view metadata");
	}
	return publishDatasets;
}

function readSequence(value: WireValue | undefined): number {
	if (value === undefined) {
		return 0;
	}
	if (!isNumber(value) || !Number.isSafeInteger(value) || value < 0) {
		throw new TypeError("sequence must be a non-negative integer");
	}
	return value;
}
