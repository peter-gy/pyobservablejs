declare module "@observablehq/parser" {
	import type { AnyNode, TemplateLiteral } from "acorn";

	type Reference = {
		name: string;
	};

	type ParsedCell = {
		references: Array<Reference>;
		body: AnyNode | null;
		fileAttachments: Map<string, ReadonlyArray<object>>;
	};

	export function parseCell(source: string): ParsedCell;
	export function parseCell(
		source: string,
		options: { tag: string; raw?: boolean },
	): ParsedCell & { body: TemplateLiteral | null };
}
