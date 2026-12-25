import { compile } from "css-select";
import type { Options } from "css-select";
import { isTraversal, parse } from "css-what";
import { Element, HTMLInputElement, HTMLOptionElement, PropertySymbol } from "happy-dom";
import type { GlobalWindow, Node, Document } from "happy-dom";
import QuerySelector from "happy-dom/lib/query-selector/QuerySelector.js";

type Test = (element: Element) => boolean;

/** A tag, a class, or an id, which Happy DOM finds in its cache. */
const SIMPLE = /^(?:\*|[a-z][a-z\d-]*|[.#][a-z_][\w-]*)$/i;

const options: Options<Node, Element> = {
	// Compiled selectors outlive changes of the document.
	cacheResults: false,
	adapter: {
		isTag: (node): node is Element => node instanceof Element,
		getName: (element) => element.localName.toLowerCase(),
		getAttributeValue: (element, name) => element.getAttribute(name) ?? undefined,
		hasAttrib: (element, name) => element.hasAttribute(name),
		getChildren: (node) => node[PropertySymbol.nodeArray],
		getParent: (element) => element.parentElement,
		getSiblings: (node) => node.parentNode?.[PropertySymbol.nodeArray] ?? [node],
		getText: (node) => node.textContent ?? "",
		removeSubsets: (nodes) => nodes,
		existsOne: (test, nodes) => findFirst(test, nodes) !== null,
		findOne: findFirst,
		findAll: (test, nodes) => findAll(test, nodes),
	},
	pseudos: {
		// The built-in class reads the markup instead of the state that the reader changed.
		checked: ":-state-checked",
		"-state-checked": (element) =>
			element instanceof HTMLOptionElement
				? element.selected
				: element instanceof HTMLInputElement && /^(?:checkbox|radio)$/.test(element.type) && element.checked,
		focus: (element) => element.ownerDocument.activeElement === element,
		"focus-visible": (element) => element.ownerDocument.activeElement === element,
		"focus-within": (element) => element.contains(element.ownerDocument.activeElement),
		defined: () => true,
		host: () => false,
		target: () => false,
	},
};

/**
 * Match selectors by the CSS standard. Happy DOM reads them with regular
 * expressions, which reject valid names and miss the selected `<option>`.
 */
export function matchStandardSelectors(window: GlobalWindow): void {
	const { querySelector, querySelectorAll, matches } = QuerySelector;
	const compiled = new Map<string, Test>();
	const test = (selector: string, scope: Node, method: string): Test => {
		const known = compiled.get(selector);
		if (known) {
			return known;
		}
		try {
			const scoped = selector.includes(":scope");
			const result = compileSelector(selector, scoped ? scope : undefined);
			if (!scoped) {
				compiled.set(selector, result);
			}
			return result;
		} catch {
			throw new window.DOMException(
				`Failed to execute '${method}': '${selector}' is not a valid selector.`,
				"SyntaxError",
			);
		}
	};
	Object.assign(QuerySelector, {
		querySelector(node: Document | Element, selector: string) {
			if (SIMPLE.test(selector)) {
				return querySelector.call(QuerySelector, node, selector);
			}
			return findFirst(test(String(selector), node, "querySelector"), node[PropertySymbol.elementArray]);
		},
		querySelectorAll(node: Document | Element, selector: string) {
			if (SIMPLE.test(selector)) {
				return querySelectorAll.call(QuerySelector, node, selector);
			}
			const found = findAll(test(String(selector), node, "querySelectorAll"), node[PropertySymbol.elementArray]);
			return new window.NodeList(PropertySymbol.illegalConstructor, found);
		},
		matches(element: Element, selector: string, settings?: Parameters<typeof matches>[2]) {
			// Style sheets rank their rules, which only Happy DOM's matcher reports.
			if (settings?.ignoreErrors || SIMPLE.test(selector)) {
				return matches.call(QuerySelector, element, selector, settings);
			}
			const scope = settings?.scope ?? element;
			return test(String(selector), scope, "matches")(element) ? { priorityWeight: 0 } : null;
		},
	});
}

function compileSelector(selector: string, scope: Node | undefined): Test {
	const groups = parse(selector);
	if (!groups.length || /^[.#]?\d/.test(selector) || groups.some(([first]) => !first || isTraversal(first))) {
		throw new SyntaxError("A selector starts with a compound selector");
	}
	// Pseudo-elements are valid and match no element.
	const elements = groups.filter((group) => group.every(({ type }) => type !== "pseudo-element"));
	return elements.length ? compile<Node, Element>(elements, options, scope) : () => false;
}

function findFirst(test: Test, nodes: ReadonlyArray<Node>): Element | null {
	for (const node of nodes) {
		if (node instanceof Element) {
			const found = test(node) ? node : findFirst(test, node[PropertySymbol.elementArray]);
			if (found) {
				return found;
			}
		}
	}
	return null;
}

function findAll(test: Test, nodes: ReadonlyArray<Node>, found: Array<Element> = []): Array<Element> {
	for (const node of nodes) {
		if (node instanceof Element) {
			if (test(node)) {
				found.push(node);
			}
			findAll(test, node[PropertySymbol.elementArray], found);
		}
	}
	return found;
}
