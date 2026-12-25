import { createDiagnostic } from "@pyobservablejs/runtime/diagnostics";
import { inspectNotebook, notebookHtml } from "@pyobservablejs/runtime/inspect";
import type { WireRecord, WireValue } from "@pyobservablejs/protocol";
import { isRecord } from "@pyobservablejs/protocol";
import { options, source } from "./request";

/** Answer a request about the source of a notebook, or return undefined for any other operation. */
export function definitionResult(message: WireRecord): object | string | undefined {
	switch (message.operation) {
		case "inspect":
			return inspectNotebook(source(message.source), options(message.options));
		case "html":
			return notebookHtml(source(message.source));
		default:
			return undefined;
	}
}

/** Answer one JSON request, for hosts whose own JavaScript engine reads notebooks. */
export function answer(request: string): string {
	try {
		// oxlint-disable-next-line typescript/no-unsafe-assignment -- JSON holds exactly the wire types.
		const message: WireValue = JSON.parse(request);
		return JSON.stringify({ result: definitionResult(isRecord(message) ? message : {}) });
	} catch (error) {
		const context = {
			origin: "engine",
			phase: "analysis",
			component: "packages/engine-ts/src/definition.ts",
			operation: "read notebook",
		} as const;
		return JSON.stringify({ error: [createDiagnostic(error, context)] });
	}
}
