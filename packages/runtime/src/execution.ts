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
	const { output = "", autoview, automutable } = definition;
	const kind = autoview ? "viewof" : automutable ? "mutable" : null;
	if (kind) {
		const { main } = runtime;
		// Notebook Kit's imports look up the views and mutables that they pass on by these names.
		const name = output.replace(autoview ? "viewof$" : "initial ", "");
		state.variables.push(main.import(`${kind}$${name}`, `${kind} ${name}`, main));
	}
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
