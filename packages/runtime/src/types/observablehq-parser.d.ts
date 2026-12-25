declare module "@observablehq/parser" {
	import type { AnyNode, ImportDeclaration, TemplateLiteral } from "acorn";

	type Reference = {
		name: string;
	};

	/** One name in the `with` clause of an import. */
	type Injection = {
		imported: { name: string };
		view?: boolean;
		mutable?: boolean;
	};

	type CellBody = Exclude<AnyNode, ImportDeclaration> | (ImportDeclaration & { injections?: Array<Injection> });

	type ParsedCell = {
		/** The name that the cell assigns, as in `x = 1` or `viewof x = input`. */
		id: AnyNode | null;
		references: Array<Reference>;
		body: CellBody | null;
		fileAttachments: Map<string, ReadonlyArray<object>>;
	};

	export function parseCell(source: string): ParsedCell;
	export function parseCell(
		source: string,
		options: { tag: string; raw?: boolean },
	): ParsedCell & { body: TemplateLiteral | null };
}
