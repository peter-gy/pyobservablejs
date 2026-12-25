import type { NotebookRuntime } from "@observablehq/notebook-kit/runtime";
import type { Variable } from "@observablehq/runtime";
import { notebookAffectedIndexes } from "./graph";
import type { NotebookAnalysis } from "./graph";

/**
 * Cells that run again when variables change. An update settles once all of them
 * have. The static graph ends at an import, while the runtime knows which of the
 * imported names depend on a value that the import passes on.
 */
export function affectedIndexes(
	{ main }: NotebookRuntime,
	analysis: NotebookAnalysis,
	names: ReadonlySet<string>,
): Set<number> {
	const changed = new Set<Variable>();
	const variable = (name: string) => main._scope.get(name);
	for (const name of names) {
		for (let source = variable(name); source; source = importSource(source)) {
			changed.add(source);
		}
	}
	for (const { _outputs } of changed) {
		for (const output of _outputs) {
			changed.add(output);
		}
	}
	const reruns = (name: string) => {
		const defined = variable(name);
		return names.has(name) || (defined !== undefined && changed.has(defined));
	};
	return new Set(
		Array.from(notebookAffectedIndexes(analysis, names)).filter((index) => {
			const { graph, definition } = analysis.cells[index];
			return (
				graph.defines.some(reruns) ||
				graph.references.some((name) => !definition?.injections?.includes(name) && reruns(name))
			);
		}),
	);
}

/** The variable of another notebook that a variable imports. */
function importSource({ _inputs: [source], _module }: Variable): Variable | undefined {
	return source && source._module !== _module ? source : undefined;
}
