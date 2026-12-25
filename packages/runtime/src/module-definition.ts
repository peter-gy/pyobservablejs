import type { Cell } from "@observablehq/notebook-kit";
import type { Module, ModuleDefinition, VariableDefinition, RuntimeValue } from "@observablehq/runtime";
import { analyzeNotebook, notebookDefinedNamesFromAnalysis } from "./graph";
import { createRuntimeDefinition } from "./definition";
import { bindDatabaseBuiltins, createRuntimeBuiltins } from "./environment";
import { registerAttachments } from "./attachments";
import { isCallable } from "./value-kind";
import type { ImportModule } from "./import-code";
import type { NormalizedNotebook, NotebookOrigin, NotebookSource } from "./source";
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
	const analysis = analyzeNotebook(notebook, [], record);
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
				defineBrokenCell(main, cell.cell, origin, cell.error);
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

/** Fail the names that a cell with a syntax error assigns. Other cells still import. */
function defineBrokenCell(module: Module, cell: Cell, origin: NotebookOrigin | undefined, cause: unknown): void {
	const [, prefix = "", name] =
		/^\s*(viewof\s+|mutable\s+)?([\p{ID_Start}$_][\p{ID_Continue}$]*)\s*=/u.exec(cell.value) ?? [];
	if (!name) {
		return;
	}
	const fail = () => {
		throw new Error(
			`Unable to compile imported notebook ${origin?.id ?? "notebook"}, cell ${cell.id}: ${String(cause)}`,
			{ cause },
		);
	};
	for (const defined of new Set([name, `${prefix.trim()} ${name}`.trim()])) {
		module.define(defined, [], fail);
	}
}
