import { describe, expect, test } from "vite-plus/test";
import { createNotebookFixture, renderProps, waitFor, widget } from "./testing";

describe("widget themes", () => {
	test("shares one set of styles between the views of a shadow root", async () => {
		const host = document.createElement("div");
		const shadow = host.attachShadow({ mode: "open" });
		const first = document.createElement("div");
		const second = document.createElement("div");
		shadow.append(first, second);
		const controller = new AbortController();
		const headStyles = Array.from(document.head.querySelectorAll("style"));
		const fixtures = [first, second].map((el) => {
			const fixture = createNotebookFixture({ _source: { cells: [] } });
			widget.render(renderProps(fixture.view, el, controller.signal, fixture.host));
			return el;
		});

		await Promise.all(fixtures.map((el) => waitFor(() => notebookRoot(el))));

		const names = Array.from(shadow.querySelectorAll("style"), (style) => style.dataset.pyobservablejs);
		expect(names).toHaveLength(2);
		expect(new Set(names)).toEqual(new Set(["host", "notebook"]));
		expect(Array.from(document.head.querySelectorAll("style"))).toEqual(headStyles);
		controller.abort();
	});

	test("restyles a live view without evaluating it again", async () => {
		const { session, view, host } = createNotebookFixture({ _source: { cells: [] }, theme: null });
		const controller = new AbortController();
		const el = document.createElement("div");

		widget.render(renderProps(view, el, controller.signal, host));
		const root = await waitFor(() => notebookRoot(el));
		expect(root.dataset.theme).toBe("host");

		session.set("theme", "slate");
		expect(root.dataset.theme).toBe("slate");
		session.set("theme", { light: "cotton", dark: "slate" });
		expect(root.dataset.theme).toBe("light-dark(cotton, slate)");
		session.set("theme", null);
		expect(root.dataset.theme).toBe("host");
		expect(notebookRoot(el)).toBe(root);
		controller.abort();
	});
});

function notebookRoot(el: HTMLElement): HTMLElement | undefined {
	return el.querySelector<HTMLElement>(".pyobservablejs-notebook") ?? undefined;
}
