import type { ModuleDefinition, VariableDefinition, RuntimeValue } from "@observablehq/runtime";
import { analyzeNotebook, notebookDefinedNamesFromAnalysis } from "./graph";
import { createRuntimeDefinition } from "./definition";
import { bindDatabaseBuiltins, createRuntimeBuiltins } from "./environment";
import { registerAttachments } from "./attachments";
import { isCallable } from "./value-kind";
import type { ImportModule } from "./import-code";
import type { NormalizedNotebook, NotebookSource } from "./source";
import { defineModuleCell, nextModuleCellId } from "./module-cell";

export type LoadedNotebook = NormalizedNotebook & Pick<NotebookSource, "attachments" | "baseUrl">;

export function createNotebookModule(
	root: HTMLElement,
	record: LoadedNotebook,
	importModule: ImportModule,
	signal: AbortSignal,
	cleanups: Array<() => void>,
	headless = false,
): ModuleDefinition {
	const { notebook, origin, runtimeProfile, attachments: attachmentInfo = {}, baseUrl } = record;
	const analysis = analyzeNotebook(notebook, [], runtimeProfile);
	const failure = analysis.cells.find((cell) => cell.definition === null);
	if (failure) {
		throw Object.assign(
			new Error(
				`Unable to compile imported notebook ${origin?.id ?? "notebook"}, cell ${failure.cell.id}: ${String(failure.error)}`,
			),
			{ cause: failure.error },
		);
	}
	const names = notebookDefinedNamesFromAnalysis(analysis);
	return (native) => {
		signal.throwIfAborted();
		const main = native.module();
		const attachments = registerAttachments(attachmentInfo, baseUrl);
		cleanups.push(() => attachments.cleanup());
		const { builtins, scope } = createRuntimeBuiltins(
			root,
			{
				attachments: attachmentInfo,
				variables: {},
				headless,
				baseUrl: baseUrl ?? root.ownerDocument.baseURI,
				runtimeProfile,
			},
			attachments,
		);
		cleanups.push(() => scope.cleanup());
		builtins.display = () => (value: RuntimeValue) => value;
		builtins.view = () => (value: { value: RuntimeValue }) => value.value;
		for (const [name, value] of Object.entries(builtins)) {
			// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- Callable library entries are variable definitions.
			main.builtin(name, [], isCallable(value) ? (value as VariableDefinition) : () => value);
		}
		bindDatabaseBuiltins(main, attachments);
		const defineCell = (cell: (typeof analysis.cells)[number]) => {
			if (!cell.definition) {
				return;
			}
			for (const imported of cell.definition.importDefinitions ?? []) {
				defineCell({ ...cell, cell: { ...cell.cell, id: nextModuleCellId(main) }, definition: imported });
			}
			const outputRoot = root.ownerDocument.createElement("div");
			const definition = createRuntimeDefinition(cell.cell, cell.definition, {
				document: scope.document,
				root: outputRoot,
				runtimeProfile,
				notebookNames: names,
				importModule,
			});
			defineModuleCell(main, definition);
		};
		for (const cell of analysis.cells) {
			defineCell(cell);
		}
		return main;
	};
}
