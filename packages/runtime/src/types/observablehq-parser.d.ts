declare module "@observablehq/parser" {
	type Reference = {
		name: string;
	};

	type ParsedCell = {
		references: Reference[];
		body: import("acorn").AnyNode | null;
		fileAttachments: Map<string, readonly object[]>;
	};

	export function parseCell(source: string): ParsedCell;
	export function parseCell(
		source: string,
		options: { tag: string; raw?: boolean },
	): ParsedCell & { body: import("acorn").TemplateLiteral | null };
}
