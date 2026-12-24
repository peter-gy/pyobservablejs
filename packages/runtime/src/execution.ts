import { runtimeImporter } from "./module-context";
import type { Cell } from "@observablehq/notebook-kit";
import type { DefineState, Definition as RuntimeDefinition, NotebookRuntime } from "@observablehq/notebook-kit/runtime";
import { createRuntimeDefinition } from "./definition";
import type { RuntimeCellDefinition, RuntimeDefinitionOptions } from "./definition";
import { defineModuleCell, nextModuleCellId } from "./module-cell";

type RuntimeObserver = Parameters<NotebookRuntime["define"]>[2];
type RuntimeVariableObserver = Parameters<NotebookRuntime["main"]["variable"]>[0];
type RuntimeVariable = ReturnType<NotebookRuntime["main"]["variable"]>;

export function defineRuntimeCell(
	runtime: NotebookRuntime,
	root: HTMLDivElement,
	cell: Cell,
	definition: RuntimeCellDefinition,
	observer?: RuntimeObserver,
	options?: RuntimeDefinitionOptions,
): DefineState {
	for (const imported of definition.importDefinitions ?? []) {
		const id = nextModuleCellId(runtime.main);
		defineModuleCell(
			runtime.main,
			createRuntimeDefinition({ ...cell, id }, imported, {
				importModule: runtimeImporter(runtime),
				...options,
				root: root.ownerDocument.createElement("div"),
			}),
		);
	}
	return defineCompiledRuntimeCell(
		runtime,
		root,
		createRuntimeDefinition(cell, definition, { importModule: runtimeImporter(runtime), ...options, root }),
		observer,
	);
}

export function defineCompiledRuntimeCell(
	runtime: NotebookRuntime,
	root: HTMLDivElement,
	definition: RuntimeDefinition,
	observer?: RuntimeObserver,
): DefineState {
	const state: DefineState = { root, expanded: [], variables: [] };
	runtime.define(state, definition, observer);
	return state;
}

export function observeRuntimeVariable(
	runtime: NotebookRuntime,
	name: string,
	observer: RuntimeVariableObserver,
): RuntimeVariable {
	return runtime.main.variable(observer).define([name], identity);
}

function identity<Value>(value: Value): Value {
	return value;
}
