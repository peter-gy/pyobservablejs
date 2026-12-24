import type { Cell } from "@observablehq/notebook-kit";
import { errorDetails } from "./diagnostics";
import { styleNotebook } from "./themes";
import type { Theme } from "./themes";

export const CLASS_NAMES = {
	host: "pyobservablejs",
	notebook: "pyobservablejs-notebook",
	cell: "pyobservablejs-cell",
	error: "pyobservablejs-error",
	source: "pyobservablejs-source",
} as const;

// Very large pinned cells render as plain text to keep source rendering responsive.
const MAX_HIGHLIGHT_CHARS = 120_000;

const LANGUAGES = {
	dot: "DOT",
	html: "HTML",
	js: "JavaScript",
	md: "Markdown",
	node: "Node.js",
	ojs: "OJS",
	python: "Python",
	r: "R",
	sql: "SQL",
	"sql.view": "SQL view",
	tex: "TeX",
	ts: "TypeScript",
	tsx: "TSX",
} satisfies Record<Cell["mode"], string>;

export function prepareNotebookShell(el: HTMLElement): void {
	el.replaceChildren();
	el.classList.add(CLASS_NAMES.host);
}

export function createNotebookRoot(parent: HTMLElement): HTMLElement {
	const root = parent.ownerDocument.createElement("div");
	root.className = `${CLASS_NAMES.notebook} observablehq observablehq-root observablehq--block`;
	parent.append(root);
	return root;
}

/** Replace a notebook's content with an error, in place of a mount that cannot continue. */
export function showNotebookError<Cause>(
	el: HTMLElement,
	cause: Cause,
	signal: AbortSignal,
	theme: Theme | null = null,
): void {
	prepareNotebookShell(el);
	const root = createNotebookRoot(el);
	styleNotebook(root, theme, signal);
	root.append(createTopLevelError(cause, el.ownerDocument));
}

export function appendCellWrapper(root: HTMLElement): HTMLElement {
	const wrapper = root.ownerDocument.createElement("div");
	wrapper.className = CLASS_NAMES.cell;
	root.append(wrapper);
	return wrapper;
}

export function createCellOutput(wrapper: HTMLElement, cell: Cell): HTMLDivElement {
	const output = wrapper.ownerDocument.createElement("div");
	output.id = `cell-${cell.id}`;
	output.className = "observablehq observablehq--cell";
	wrapper.append(output);
	return output;
}

export function createTopLevelError<Cause>(cause: Cause, document: Document = window.document): HTMLElement {
	const pre = document.createElement("pre");
	pre.className = CLASS_NAMES.error;
	pre.setAttribute("role", "alert");
	const { name, message } = errorDetails(cause);
	pre.textContent = `${name}: ${message}`;
	return pre;
}

export function renderSource(cell: Cell, signal: AbortSignal, document: Document = window.document): HTMLElement {
	const pre = document.createElement("pre");
	pre.className = CLASS_NAMES.source;
	pre.dataset.language = LANGUAGES[cell.mode];
	pre.tabIndex = 0;
	pre.setAttribute("aria-label", `${LANGUAGES[cell.mode]} source`);
	const code = document.createElement("code");
	code.textContent = cell.value;
	pre.append(code);
	if (cell.value.length <= MAX_HIGHLIGHT_CHARS) {
		// The plain source stays when a grammar cannot load.
		void import("./highlight")
			.then(({ highlightSource }) => highlightSource(code, cell.mode, signal))
			.catch(() => undefined);
	}
	return pre;
}
