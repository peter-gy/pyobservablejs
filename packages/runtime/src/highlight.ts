import { highlightCode, tagHighlighter, tags } from "@lezer/highlight";
import type { Parser } from "@lezer/common";
import type { Cell } from "@observablehq/notebook-kit";

// The classes and tags that Notebook Kit's highlight.css and Markdown blocks use.
const highlighter = tagHighlighter([
	{ tag: tags.link, class: "tok-link" },
	{ tag: [tags.heading, tags.strong], class: "tok-strong" },
	{ tag: tags.emphasis, class: "tok-emphasis" },
	{ tag: [tags.keyword, tags.typeName], class: "tok-keyword" },
	{ tag: tags.atom, class: "tok-atom" },
	{ tag: [tags.bool, tags.escape, tags.number], class: "tok-literal" },
	{ tag: [tags.string, tags.regexp], class: "tok-string" },
	{ tag: tags.comment, class: "tok-comment" },
	{ tag: tags.invalid, class: "tok-invalid" },
	{ tag: tags.variableName, class: "tok-variable" },
	{ tag: [tags.definition(tags.variableName), tags.className, tags.propertyName], class: "tok-definition" },
	{ tag: tags.meta, class: "tok-meta" },
]);

const SQL_TOKEN =
	/(?<comment>--.*|\/\*[\s\S]*?(?:\*\/|$))|(?<string>'(?:[^']|'')*'?)|(?<literal>\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b)|(?<keyword>\b(?:all|alter|and|anti|any|array|as|asc|between|by|case|cast|create|cross|cube|delete|desc|describe|distinct|drop|else|end|except|exclude|exists|false|filter|first|following|from|full|group|having|if|ilike|in|inner|insert|intersect|interval|into|is|join|last|lateral|left|like|limit|macro|natural|not|null|nulls|offset|on|or|order|outer|over|partition|pivot|positional|preceding|qualify|range|recursive|replace|right|rollup|rows|sample|select|semi|set|sets|summarize|table|temp|temporary|then|true|unbounded|union|unnest|unpivot|update|using|values|view|when|where|window|with|within)\b)/gi;

/** Replace the text of a code element with highlighted tokens, when its language has a grammar. */
export async function highlightSource(code: HTMLElement, mode: Cell["mode"], signal: AbortSignal): Promise<void> {
	const source = code.textContent;
	const document = code.ownerDocument;
	const tokens = document.createDocumentFragment();
	const emit = (text: string, className?: string | null) => {
		if (!className) {
			tokens.append(text);
			return;
		}
		const token = document.createElement("span");
		token.className = className;
		token.textContent = text;
		tokens.append(token);
	};
	if (mode === "sql" || mode === "sql.view") {
		let end = 0;
		for (const match of source.matchAll(SQL_TOKEN)) {
			const [kind] = Object.entries(match.groups ?? {}).find(([, text]) => text !== undefined) ?? [];
			emit(source.slice(end, match.index));
			emit(match[0], `tok-${kind}`);
			end = match.index + match[0].length;
		}
		emit(source.slice(end));
	} else {
		const parser = await loadParser(mode);
		if (!parser || signal.aborted) {
			return;
		}
		highlightCode(source, parser.parse(source), highlighter, emit, () => tokens.append("\n"));
	}
	code.replaceChildren(tokens);
}

async function loadParser(mode: Cell["mode"]): Promise<Parser | undefined> {
	switch (mode) {
		case "js":
		case "ojs":
			return (await import("@lezer/javascript")).parser;
		case "node":
		case "ts":
			return (await import("@lezer/javascript")).parser.configure({ dialect: "ts" });
		case "tsx":
			return (await import("@lezer/javascript")).parser.configure({ dialect: "jsx ts" });
		case "python":
			return (await import("@lezer/python")).parser;
		case "html":
			return (await import("@lezer/html")).parser;
		case "md":
			return (await import("@lezer/markdown")).parser;
		default:
			return undefined;
	}
}
