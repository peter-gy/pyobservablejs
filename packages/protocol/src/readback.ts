import type { CellInspection, NotebookState } from "@pyobservablejs/runtime";
import { createDiagnostic, errorDetails } from "@pyobservablejs/runtime/diagnostics";
import type { Diagnostic, DiagnosticOrigin, ErrorDetail } from "@pyobservablejs/runtime/diagnostics";
import { toWireValue } from "./values";
import type { WireBudget, WireValues } from "./values";

export type WireCell = {
	revision: number;
	status: "pending" | "success" | "error";
	values: WireValues;
	errors: Array<ErrorDetail & { phase: "analysis" | "evaluation" | "rendering" | "serialization"; variable?: string }>;
};
export type WireReadback = {
	revision: number;
	input_revision: number | null;
	settled_revision: number | null;
	pending: boolean;
	results: Record<string, WireCell>;
	errors: Array<ErrorDetail & { phase: WireCell["errors"][number]["phase"] }>;
};

export function encodeCellResult(
	result: NotebookState["results"][number],
	budget: WireBudget,
	context: { offset: number; cell?: CellInspection; origin: DiagnosticOrigin },
) {
	const { origin, cell } = context;
	const values: WireValues = {};
	const errors: WireCell["errors"] = [...result.errors];
	const diagnostics: Array<Diagnostic> = [];
	for (const [name, value] of Object.entries(result.values)) {
		try {
			Object.defineProperty(values, name, {
				value: toWireValue(value, budget),
				enumerable: true,
				configurable: true,
				writable: true,
			});
		} catch (error) {
			const diagnostic = createDiagnostic(error, {
				origin,
				phase: "serialization",
				component: "packages/protocol/src/values.ts",
				operation: "serialize cell value",
				variable: name,
				cell: cell && { index: cell.index, id: cell.id, key: cell.key, mode: cell.mode, source: cell.source },
			});
			diagnostics.push(diagnostic);
			errors.push({ ...errorDetails(error), phase: "serialization", variable: name });
		}
	}
	const value: WireCell = {
		revision: result.revision + context.offset,
		status: errors.length ? "error" : result.status,
		values,
		errors,
	};
	return { value, diagnostics };
}
