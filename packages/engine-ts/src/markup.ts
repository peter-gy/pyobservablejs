import { Comment, Document, DocumentType, Element, HTMLScriptElement, PropertySymbol, Text } from "happy-dom";
import type { Attr, DocumentFragment, GlobalWindow, Node } from "happy-dom";
import HTMLParser from "happy-dom/lib/html-parser/HTMLParser.js";
import { html as names, parse, parseFragment } from "parse5";
import type { Token, TreeAdapter, TreeAdapterTypeMap } from "parse5";

type HTMLTemplateElement = InstanceType<GlobalWindow["HTMLTemplateElement"]>;
type DOMNodes = TreeAdapterTypeMap<
	Node,
	Node,
	Node,
	Document,
	DocumentFragment,
	Element,
	Comment,
	Text,
	HTMLTemplateElement,
	DocumentType
>;

/**
 * Parse HTML by the HTML standard. Happy DOM's own parser reads the text of
 * `<textarea>` and `<title>` as markup and adds no `<tbody>` in templates.
 */
export function parseStandardMarkup(window: GlobalWindow): void {
	const parseLoosely = HTMLParser.prototype.parse;
	HTMLParser.prototype.parse = function parseMarkup(html, root) {
		if (this["evaluateScripts"]) {
			// `document.write` adds to a page that already has its structure.
			return parseLoosely.call(this, html, root);
		}
		if (root instanceof Document) {
			root.replaceChildren();
			return parse(String(html), { treeAdapter: treeAdapter(root), scriptingEnabled: false });
		}
		const document = root?.[PropertySymbol.ownerDocument] ?? window.document;
		const context = root instanceof Element ? root : null;
		const nodes = parseFragment<DOMNodes>(context, String(html), {
			treeAdapter: treeAdapter(document),
			// Templates and parsed pages run no scripts, so they show the content of `<noscript>`.
			scriptingEnabled: context !== null,
		});
		if (!root) {
			return nodes;
		}
		// Elements connect to the page when they are complete.
		root[PropertySymbol.appendChild](nodes, true);
		return root;
	};
}

function isText(node: Node | null | undefined): node is Text {
	return node instanceof Text;
}

function treeAdapter(document: Document): TreeAdapter<DOMNodes> {
	const attribute = ({ name, value, namespace, prefix }: Token.Attribute): Attr => {
		// The parser accepts names that `createAttribute` rejects.
		const attr = document.createAttribute("name");
		attr[PropertySymbol.name] = prefix ? `${prefix}:${name}` : name;
		attr[PropertySymbol.localName] = name;
		attr[PropertySymbol.prefix] = prefix || null;
		attr[PropertySymbol.namespaceURI] = namespace ?? null;
		attr[PropertySymbol.value] = value;
		return attr;
	};
	const adopt = (element: Element, attributes: ReadonlyArray<Token.Attribute>) => {
		for (const item of attributes) {
			const attr = attribute(item);
			if (!element.attributes.getNamedItem(attr.name)) {
				element.attributes[PropertySymbol.setNamedItem](attr);
			}
		}
	};
	const insertText = (parent: Node, text: string, before: Node | null) => {
		const previous = before ? before.previousSibling : parent.lastChild;
		if (isText(previous)) {
			previous.data += text;
		} else {
			parent[PropertySymbol.insertBefore](document.createTextNode(text), before, true);
		}
	};
	return {
		createDocument: () => document,
		createDocumentFragment: () => document.createDocumentFragment(),
		createCommentNode: (data) => document.createComment(data),
		createTextNode: (data) => document.createTextNode(data),
		createElement(name, namespace, attributes) {
			const element = document.createElementNS(namespace, name);
			if (element instanceof HTMLScriptElement) {
				// Scripts that arrive as markup never run.
				element[PropertySymbol.disableEvaluation] = true;
			}
			adopt(element, attributes);
			return element;
		},
		adoptAttributes: adopt,
		appendChild: (parent, child) => {
			parent[PropertySymbol.appendChild](child, true);
		},
		insertBefore: (parent, child, reference) => {
			parent[PropertySymbol.insertBefore](child, reference, true);
		},
		insertText: (parent, text) => insertText(parent, text, null),
		insertTextBefore: insertText,
		detachNode: (node) => {
			node.parentNode?.[PropertySymbol.removeChild](node);
		},
		// Happy DOM creates the content of a template with the element.
		setTemplateContent: () => {},
		getTemplateContent: (template) => template.content,
		setDocumentType(_document, name, publicId, systemId) {
			document.append(document.implementation.createDocumentType(name, publicId, systemId));
		},
		setDocumentMode: () => {},
		getDocumentMode: () => names.DOCUMENT_MODE.NO_QUIRKS,
		getFirstChild: (node) => node.firstChild,
		getChildNodes: (node) => [...node.childNodes],
		getParentNode: (node) => node.parentNode,
		getAttrList: (element) => Array.from(element.attributes, ({ name, value }) => ({ name, value: value ?? "" })),
		getTagName: (element) => element.localName,
		// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The parser only compares it with known namespaces.
		getNamespaceURI: (element) => element.namespaceURI as names.NS,
		getTextNodeContent: (node) => node.data,
		getCommentNodeContent: (node) => node.data,
		getDocumentTypeNodeName: (node) => node.name,
		getDocumentTypeNodePublicId: (node) => node.publicId,
		getDocumentTypeNodeSystemId: (node) => node.systemId,
		isTextNode: isText,
		isCommentNode: (node): node is Comment => node instanceof Comment,
		isDocumentTypeNode: (node): node is DocumentType => node instanceof DocumentType,
		isElementNode: (node): node is Element => node instanceof Element,
		// Nodes keep no record of their place in the source.
		getNodeSourceCodeLocation: () => null,
		setNodeSourceCodeLocation: () => {},
		updateNodeSourceCodeLocation: () => {},
	};
}
