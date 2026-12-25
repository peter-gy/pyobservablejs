import { GlobalWindow } from "happy-dom";
import { expect, test } from "vite-plus/test";
import { matchStandardSelectors } from "../src/selectors";

const window = new GlobalWindow();
matchStandardSelectors(window);
const { document } = window;
document.body.innerHTML = `
	<my_tag class="a_b"><a href="x">link</a></my_tag>
	<ul><li>1</li><li class="x">2</li><li><b></b></li></ul>
	<select><option>a</option><option selected>b</option></select>`;

function found(selector: string): Array<string> {
	return Array.from(document.querySelectorAll(selector), (element) => element.outerHTML);
}

test("matches names, spaces, and flags that the CSS syntax allows", () => {
	expect(document.querySelector("my_tag > a")?.textContent).toBe("link");
	expect(found(".a_b a[ href = 'X' i ]")).toEqual(['<a href="x">link</a>']);
	expect(found("li:nth-child(2n+1):not(.x)")).toEqual(["<li>1</li>", "<li><b></b></li>"]);
	expect(found("ul :empty")).toEqual(["<b></b>"]);
});

test("follows the state of controls", () => {
	const select = document.querySelector("select");
	expect(select?.querySelector("option:checked")?.textContent).toBe("b");
	if (select) {
		select.value = "a";
	}
	expect(select?.querySelector("option:checked")?.textContent).toBe("a");
});

test("resolves :scope against each element", () => {
	const [first, second] = document.querySelectorAll("li");
	expect(document.querySelector("ul")?.querySelectorAll(":scope > li").length).toBe(3);
	expect(second.closest("ul > li")).toBe(second);
	expect(first.querySelector(":scope > b")).toBeNull();
});

test("rejects invalid selectors", () => {
	for (const selector of ["> b", "a[", ".1a", ""]) {
		expect(() => document.querySelector(selector)).toThrow("Failed to execute");
	}
});
