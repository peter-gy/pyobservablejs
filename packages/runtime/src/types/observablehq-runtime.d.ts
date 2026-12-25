declare module "@observablehq/runtime" {
	export interface RuntimeObject {
		toString(): string;
	}

	export interface RuntimeRecord {
		[name: string]: RuntimeValue;
	}

	export type RuntimeValue =
		| null
		| undefined
		| boolean
		| number
		| bigint
		| string
		| symbol
		| RuntimeRecord
		| RuntimeObject;
	export type RuntimeLibrary = Record<string, RuntimeValue>;
	// Observable resolves definition inputs from the notebook graph at runtime, so
	// a definition declares the types that it expects.
	// oxlint-disable-next-line typescript/no-explicit-any
	export type VariableDefinition = (...inputs: Array<any>) => RuntimeValue;

	type VariableOptions = {
		shadow?: Record<string, () => RuntimeValue>;
	};

	export type ObserverOption = Observer | boolean | null;
	export type ObserverFactory = (name: string) => ObserverOption;
	export type ModuleDefinition = (runtime: Runtime, observer: ObserverFactory) => Module | void;

	export interface Observer {
		pending?(): void;
		fulfilled?(value: RuntimeValue, name?: string): void;
		rejected?(cause: RuntimeValue, name?: string): void;
	}

	export class RuntimeError extends Error {
		constructor(message: string, input?: string);
		readonly input?: string;
	}

	export class Runtime {
		constructor(library?: RuntimeLibrary);
		_builtin: Module;
		_compute(): Promise<void>;
		dispose(): void;
		module(define?: ModuleDefinition, observer?: ObserverFactory): Module;
	}

	export class Module {
		_runtime: Runtime;
		_scope: Map<string, Variable>;
		_builtins: Map<string, readonly [inputs: ReadonlyArray<string>, definition: VariableDefinition]>;
		_resolve(name: string): Variable;
		builtin(name: string, value: RuntimeValue): void;
		builtin(name: string, inputs: ReadonlyArray<string>, definition: VariableDefinition): void;
		variable(observer?: ObserverOption, options?: VariableOptions): Variable;
		define(inputs: Array<string>, definition: VariableDefinition): Variable;
		define(name: string | null, inputs: Array<string>, definition: VariableDefinition): Variable;
		import(name: string, module: Module): Variable;
		import(remote: string, name: string, module: Module): Variable;
		redefine(name: string, inputs: Array<string>, definition: VariableDefinition): Variable;
		value(name: string): Promise<RuntimeValue>;
	}

	export class Variable {
		_module: Module;
		_inputs: Array<Variable>;
		_outputs: Set<Variable>;
		_observer: ObserverOption;
		_version: number;
		_shadow: Map<string, Variable>;
		_promise: Promise<RuntimeValue>;
		_definition: RuntimeValue;
		constructor(type: number, module: Module, observer?: ObserverOption, options?: VariableOptions);
		define(inputs: Array<string>, definition: VariableDefinition): Variable;
		define(name: string | null, inputs: Array<string>, definition: VariableDefinition): Variable;
		import(name: string, module: Module): Variable;
		import(remote: string, name: string, module: Module): Variable;
		delete(): Variable;
		dispose(): void;
	}
}
