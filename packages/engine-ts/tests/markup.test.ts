import { GlobalWindow } from "happy-dom";
import { expect, test } from "vite-plus/test";
import { parseStandardMarkup } from "../src/markup";

const window = new GlobalWindow();
parseStandardMarkup(window);
const { document } = window;

function template(html: string): string {
	const element = document.createElement("template");
	element.innerHTML = html;
	return element.innerHTML;
}

test("parses a page into its document", () => {
	const page = new window.DOMParser().parseFromString(
		'<!doctype html><title>T</title><notebook><script id="1" type="module">1 < 2</script></notebook>',
		"text/html",
	);
	expect(page.doctype?.name).toBe("html");
	expect(page.title).toBe("T");
	expect(page.querySelector("notebook > script")?.textContent).toBe("1 < 2");
});

test("keeps the text of a text area", () => {
	document.body.innerHTML = "<textarea>\n<b>a</b> &amp; << b</textarea>";
	expect(document.querySelector("textarea")?.value).toBe("<b>a</b> & << b");
});

test("completes and repairs tables", () => {
	expect(template("<table><tr><td>1<td>2")).toBe("<table><tbody><tr><td>1</td><td>2</td></tr></tbody></table>");
	expect(template("<tr><td>1")).toBe("<tr><td>1</td></tr>");
	expect(template("<table><p>x</p><tr></tr></table>")).toBe("<p>x</p><table><tbody><tr></tr></tbody></table>");
});

test("parses inside the element that receives the markup", () => {
	const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	svg.innerHTML = '<lineargradient id="a"/><use xlink:href="#a"/>';
	const [gradient, use] = svg.children;
	expect(gradient.localName).toBe("linearGradient");
	expect(use.getAttributeNS("http://www.w3.org/1999/xlink", "href")).toBe("#a");
});
