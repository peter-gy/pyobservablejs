import { transpileTemplate } from "@observablehq/notebook-kit";
import type { Cell } from "@observablehq/notebook-kit";
import { parseCell } from "@observablehq/parser";

/** Template tags by cell mode. ObservableHQ compiles HTML cells to `htl.html`. */
const TAGS: Partial<Record<Cell["mode"], string>> = { dot: "dot", html: "htl.html", md: "md", tex: "tex.block" };

export function observableTemplateCell(cell: Cell): Cell {
	const tag = TAGS[cell.mode];
	if (!cell.value || !tag) {
		return cell;
	}
	const template = parseCell(cell.value, { tag }).body;
	if (!template) {
		return cell;
	}
	let value = `${tag}\``;
	for (const [index, quasi] of template.quasis.entries()) {
		// Notebook Kit escapes literal text while Observable's parser preserves
		// viewof, mutable, and yield expressions inside interpolation boundaries.
		value += transpileTemplate(cell.value.slice(quasi.start, quasi.end), "", cell.mode !== "md").slice(1, -1);
		const expression = template.expressions[index];
		if (expression) {
			value += `\${${cell.value.slice(expression.start, expression.end)}}`;
		}
	}
	value += "`";
	return { ...cell, mode: "ojs", value: cell.output ? `${cell.output} = ${value}` : value };
}
