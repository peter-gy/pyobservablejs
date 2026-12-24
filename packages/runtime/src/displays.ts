import { resolveImportDefault } from "@observablehq/notebook-kit";
import { display, library, type DisplayMode } from "@observablehq/notebook-kit/runtime";
import { isReactElement } from "./react-element";
import type { RuntimeValue } from "./values";

/** Displays that Notebook Kit renders after their cells settle. */
export class PendingDisplays {
	#react = false;
	#table = false;

	add(value: RuntimeValue, mode?: DisplayMode): void {
		if (mode === "table") this.#table = true;
		else if (isReactElement(value)) this.#react = true;
	}

	/** Wait until everything displayed so far is in the document. */
	async committed(signal: AbortSignal): Promise<void> {
		const pending = [...(this.#react ? [commitReactRoot()] : []), ...(this.#table ? [insertTables()] : [])];
		if (!pending.length) return;
		await new Promise<void>((resolve, reject) => {
			const abort = () => reject(signal.reason);
			if (signal.aborted) return abort();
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
	const [{ createElement }, { createRoot }] = await Promise.all([library.React(), library.ReactDOM()]);
	// The first displays call render in microtasks of this same module load.
	await nextTask();
	const root = createRoot(document.createElement("div"));
	await new Promise<void>((resolve) => {
		root.render(createElement("i", { ref: () => resolve() }));
	});
	root.unmount();
}

function nextTask(): Promise<void> {
	return new Promise((resolve) => setTimeout(resolve));
}

/** Render displayed values into static markup, for hosts that evaluate without a view. */
export async function displayHtml(values: readonly RuntimeValue[], mode?: DisplayMode): Promise<string> {
	return (await Promise.all(values.map((value) => valueHtml(value, mode)))).join("");
}

async function valueHtml(value: RuntimeValue, mode?: DisplayMode): Promise<string> {
	if (isReactElement(value)) {
		const server = await import(/* @vite-ignore */ resolveImportDefault("npm:react-dom/server"));
		return server.renderToStaticMarkup(value);
	}
	if (mode === "table") {
		const inputs: object = await library.Inputs();
		// SAFETY: Notebook Kit re-exports Observable Inputs, whose module declares no types.
		return (inputs as { table(value: RuntimeValue): HTMLElement }).table(value).outerHTML;
	}
	const root = document.createElement("div");
	// Display a copy, since the element stays in the runtime for other cells. Notebook
	// Kit inspects elements that already have a parent.
	const detached = value instanceof Node && !value.parentNode;
	display({ root, expanded: [] }, detached ? value.cloneNode(true) : value);
	return root.innerHTML;
}
