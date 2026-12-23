import { library } from "@observablehq/notebook-kit/runtime";

/**
 * Wait for the React elements displayed so far. Notebook Kit loads React DOM and
 * renders them after their cells settle. React commits roots in the order they
 * rendered, so the commit of one more root follows theirs.
 */
export function reactCommitted(signal: AbortSignal): Promise<void> {
	return new Promise((resolve, reject) => {
		const abort = () => reject(signal.reason);
		if (signal.aborted) return abort();
		signal.addEventListener("abort", abort, { once: true });
		commitRoot()
			.then(resolve, reject)
			.finally(() => signal.removeEventListener("abort", abort));
	});
}

async function commitRoot(): Promise<void> {
	const [{ createElement }, { createRoot }] = await Promise.all([library.React(), library.ReactDOM()]);
	// The first displays call render in microtasks of this same module load.
	await new Promise((resolve) => setTimeout(resolve));
	const root = createRoot(document.createElement("div"));
	await new Promise<void>((resolve) => {
		root.render(createElement("i", { ref: () => resolve() }));
	});
	root.unmount();
}
