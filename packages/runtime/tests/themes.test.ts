import { afterEach, describe, expect, test } from "vite-plus/test";
import { mountNotebook, showNotebookError } from "../src/index";
import type { MountOptions, NotebookSpec } from "../src/index";

const lifetime = { controller: new AbortController() };

afterEach(() => {
	lifetime.controller.abort();
	lifetime.controller = new AbortController();
	document.body.replaceChildren();
	document.body.removeAttribute("style");
});

function mount(source: string | NotebookSpec, options: MountOptions = {}, parent: ParentNode = document.body) {
	const el = document.createElement("div");
	parent.append(el);
	const mounted = mountNotebook(el, source, { ...options, signal: lifetime.controller.signal });
	return { mounted, el, root: notebook(el) };
}

function notebook(el: HTMLElement): HTMLElement {
	const root = el.querySelector<HTMLElement>(".pyobservablejs-notebook");
	if (!root) {
		throw new Error("The mount has no notebook root");
	}
	return root;
}

describe("notebook themes", () => {
	test("reads the theme that a source names and matches the page without one", () => {
		expect(mount({ cells: [] }).root.dataset.theme).toBe("host");
		expect(mount("<notebook></notebook>").root.dataset.theme).toBe("host");
		expect(mount({ cells: [], theme: "ink" }).root.dataset.theme).toBe("ink");
		expect(mount('<notebook theme="light-dark(cotton, slate)"></notebook>').root.dataset.theme).toBe(
			"light-dark(cotton, slate)",
		);
	});

	test("lets the mount override the source", () => {
		expect(mount('<notebook theme="ink"></notebook>', { theme: "air" }).root.dataset.theme).toBe("air");
		expect(mount('<notebook theme="ink"></notebook>', { theme: null }).root.dataset.theme).toBe("host");
	});

	test("restyles without replacing the rendered cells", () => {
		const { mounted, el, root } = mount({ cells: [{ id: 1, mode: "md", value: "Hello" }] });
		const cell = root.firstElementChild;

		mounted.setTheme("midnight");

		expect(notebook(el)).toBe(root);
		expect(root.firstElementChild).toBe(cell);
		expect(root.dataset.theme).toBe("midnight");
	});

	test("infers the color scheme of a page that declares none from its text", () => {
		document.body.style.color = "rgb(230, 230, 230)";
		expect(mount({ cells: [] }).root.style.getPropertyValue("color-scheme")).toBe("dark");
		document.body.style.color = "rgba(0, 0, 0, 0.87)";
		expect(mount({ cells: [] }).root.style.getPropertyValue("color-scheme")).toBe("light");
	});

	test("leaves the color scheme to a page or a single theme that sets one", () => {
		document.body.style.color = "rgb(230, 230, 230)";
		expect(mount({ cells: [], theme: "air" }).root.style.getPropertyValue("color-scheme")).toBe("");
		document.body.style.setProperty("color-scheme", "dark");
		expect(mount({ cells: [] }).root.style.getPropertyValue("color-scheme")).toBe("");
	});

	test("takes the page's background from the nearest element that paints one", () => {
		const host = document.createElement("div");
		host.style.backgroundColor = "rgb(24, 28, 26)";
		const shadow = host.attachShadow({ mode: "open" });
		document.body.append(host);

		const { root } = mount({ cells: [] }, {}, shadow);

		expect(root.style.getPropertyValue("--pyobservablejs-host-background")).toBe("rgb(24, 28, 26)");
	});

	test("places its styles before the ones that cells add to a shadow root", () => {
		const host = document.createElement("div");
		const shadow = host.attachShadow({ mode: "open" });
		document.body.append(host);

		const { root } = mount({ cells: [] }, {}, shadow);

		const styles = Array.from(shadow.querySelectorAll("style"));
		expect(styles).toHaveLength(2);
		for (const style of styles) {
			expect(style.compareDocumentPosition(root) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
		}
	});

	test("shows a failed mount inside a styled notebook", () => {
		const el = document.createElement("div");
		document.body.append(el);

		showNotebookError(el, new RangeError("too large"), lifetime.controller.signal);

		expect(notebook(el).querySelector('[role="alert"]')?.textContent).toBe("RangeError: too large");
	});
});

describe("pinned source", () => {
	test("highlights a language with a grammar and keeps its text", async () => {
		const source = "const answer = 42; // note";
		const { root } = mount({ cells: [{ id: 1, mode: "js", value: source, pinned: true }] }, { showSource: true });
		const panel = root.querySelector<HTMLElement>(".pyobservablejs-source");

		await expect.poll(() => panel?.querySelector(".tok-keyword")?.textContent).toBe("const");
		expect(panel?.querySelector(".tok-comment")?.textContent).toBe("// note");
		expect(panel?.textContent).toBe(source);
		expect(panel?.dataset.language).toBe("JavaScript");
	});

	test("highlights SQL, which Notebook Kit has no grammar for", async () => {
		const source = "SELECT 'it''s', 1.5 AS n -- from\nFROM t /* block\ncomment */ WHERE name = 'x'";
		const { root } = mount(
			{ cells: [{ id: 1, mode: "sql", value: source, pinned: true, database: "db" }] },
			{ showSource: true },
		);
		const panel = root.querySelector<HTMLElement>(".pyobservablejs-source");
		const tokens = (name: string) => Array.from(panel?.querySelectorAll(name) ?? [], (token) => token.textContent);

		await expect.poll(() => tokens(".tok-keyword")).toEqual(["SELECT", "AS", "FROM", "WHERE"]);
		expect(tokens(".tok-string")).toEqual(["'it''s'", "'x'"]);
		expect(tokens(".tok-comment")).toEqual(["-- from", "/* block\ncomment */"]);
		expect(tokens(".tok-literal")).toEqual(["1.5"]);
		expect(panel?.textContent).toBe(source);
	});
});
