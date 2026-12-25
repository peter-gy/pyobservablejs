import { resolveImportDefault } from "@observablehq/notebook-kit";
import { display, library } from "@observablehq/notebook-kit/runtime";
import type { DisplayMode } from "@observablehq/notebook-kit/runtime";
import { isReactElement } from "./react-element";
import type { RuntimeValue } from "./values";

// The parts of these modules that this file calls. Notebook Kit loads them from its CDN.
type ReactModule = { createElement(type: string, props: { ref(): void }): RuntimeValue };
type ReactDOMModule = { createRoot(root: Element): { render(node: RuntimeValue): void; unmount(): void } };
type ReactServerModule = { renderToStaticMarkup(node: RuntimeValue): string };
type InputsModule = { table(value: RuntimeValue): HTMLElement };

/** Displays that Notebook Kit renders after their cells settle. */
export class PendingDisplays {
	#react = false;
	#table = false;

	add(value: RuntimeValue, mode?: DisplayMode): void {
		if (mode === "table") {
			this.#table = true;
		} else if (isReactElement(value)) {
			this.#react = true;
		}
	}

	/** Wait until everything displayed so far is in the document. */
	async committed(signal: AbortSignal): Promise<void> {
		const pending = [...(this.#react ? [commitReactRoot()] : []), ...(this.#table ? [insertTables()] : [])];
		if (!pending.length) {
			return;
		}
		await new Promise<void>((resolve, reject) => {
			const abort = () => reject(signal.reason);
			if (signal.aborted) {
				abort();
				return;
			}
			signal.addEventListener("abort", abort, { once: true });
			Promise.all(pending)
				.then(() => resolve(), reject)
				.finally(() => signal.removeEventListener("abort", abort));
		});
	}
}

/** Notebook Kit inserts tables in microtasks of the module load that this call shares. */
async function insertTables(): Promise<void> {
	await library.Inputs();
	await nextTask();
}

/** React commits roots in the order they rendered, so the commit of one more root follows theirs. */
async function commitReactRoot(): Promise<void> {
	// oxlint-disable-next-line typescript/no-unsafe-assignment -- Notebook Kit declares both modules as any.
	const [{ createElement }, { createRoot }]: [ReactModule, ReactDOMModule] = await Promise.all([
		library.React(),
		library.ReactDOM(),
	]);
	// The first displays call render in microtasks of this same module load.
	await nextTask();
	const root = createRoot(document.createElement("div"));
	await new Promise<void>((resolve) => {
		root.render(createElement("i", { ref: () => resolve() }));
	});
	root.unmount();
}

function nextTask(): Promise<void> {
	return new Promise((resolve) => {
		setTimeout(resolve);
	});
}

const outputs = new WeakSet<Node>();

/** Put a displayed element in the document, where cells that query the page find it. */
export function placeElement(output: HTMLElement, value: RuntimeValue): void {
	if (value instanceof Element && !value.parentNode && !value.contains(output)) {
		outputs.add(output);
		output.append(value);
	}
}

/** Render displayed values into static markup, for hosts that evaluate without a view. */
export async function displayHtml(values: ReadonlyArray<RuntimeValue>, mode?: DisplayMode): Promise<string> {
	return (await Promise.all(values.map((value) => valueHtml(value, mode)))).join("");
}

async function valueHtml(value: RuntimeValue, mode?: DisplayMode): Promise<string> {
	if (isReactElement(value)) {
		// oxlint-disable-next-line typescript/no-unsafe-assignment -- A module loaded by URL has no types.
		const server: ReactServerModule = await import(/* @vite-ignore */ resolveImportDefault("npm:react-dom/server"));
		return server.renderToStaticMarkup(value);
	}
	if (mode === "table") {
		// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- Observable Inputs declares no types.
		const inputs = (await library.Inputs()) as InputsModule;
		return inputs.table(value).outerHTML;
	}
	const root = document.createElement("div");
	// Display a copy, since the element stays in the runtime for other cells. Notebook
	// Kit inspects elements that another element holds, apart from a cell's output.
	const shown = value instanceof Node && (!value.parentNode || outputs.has(value.parentNode));
	display({ root, expanded: [] }, shown ? value.cloneNode(true) : value);
	return root.innerHTML;
}
