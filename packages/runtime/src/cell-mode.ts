import type { Cell } from "@observablehq/notebook-kit";

/** Modes whose cells are ECMAScript modules, optionally with types and JSX. */
type ModuleMode = Extract<Cell["mode"], "js" | "ts" | "tsx">;

export function isModuleMode(mode: Cell["mode"]): mode is ModuleMode {
	return mode === "js" || mode === "ts" || mode === "tsx";
}
