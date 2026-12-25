import { parse } from "acorn";
import type { Literal, Program } from "acorn";
import { simple } from "acorn-walk";
import { attachmentName } from "./attachment-info";
import type { AttachmentInfo } from "./attachment-info";
import { isString } from "./value-kind";

type Files = Readonly<Record<string, AttachmentInfo>>;

const RELATIVE = /^\.\.?\//;

/** The attachment that a relative import names, or null for any other import. */
export function moduleName(specifier: string, importer = ""): string | null {
	return RELATIVE.test(specifier) ? attachmentName(`${importer.replace(/[^/]*$/, "")}${specifier}`) : null;
}

/**
 * The URL that loads a relative import, or null when no attachment provides it.
 * Embedded modules carry the modules that they import in turn.
 */
export function moduleUrl(specifier: string, files: Files): string | null {
	const name = moduleName(specifier);
	return name === null ? null : embeddedUrl(name, files, []);
}

/** Load the relative imports of a compiled cell body from attachments. */
export function embedImports(body: string, files: Files): string {
	return replaceImports(`(${body})`, (specifier) => moduleUrl(specifier, files)).slice(1, -1);
}

function embeddedUrl(name: string, files: Files, importers: ReadonlyArray<string>): string | null {
	if (!Object.hasOwn(files, name)) {
		return null;
	}
	const { url } = files[name];
	const code = dataUrlText(url);
	if (code === null) {
		return url;
	}
	if (importers.includes(name)) {
		throw new Error(`Circular import of the local module ${name}`);
	}
	const embedded = replaceImports(code, (specifier) => {
		const imported = moduleName(specifier, name);
		return imported && embeddedUrl(imported, files, [...importers, name]);
	});
	return `data:text/javascript;charset=utf-8,${encodeURIComponent(embedded)}`;
}

function replaceImports(code: string, resolve: (specifier: string) => string | null): string {
	let result = code;
	for (const { value, start, end } of relativeImports(code).reverse()) {
		const url = resolve(value);
		if (url) {
			result = result.slice(0, start) + JSON.stringify(url) + result.slice(end);
		}
	}
	return result;
}

/** Attachments that the embedded modules among `names` import, directly or through each other. */
export function importedModules(names: Iterable<string>, files: Files): Set<string> {
	const found = new Set(names);
	for (const name of found) {
		const code = Object.hasOwn(files, name) ? dataUrlText(files[name].url) : null;
		for (const { value } of code === null ? [] : relativeImports(code)) {
			const imported = moduleName(value, name);
			if (imported) {
				found.add(imported);
			}
		}
	}
	return found;
}

/** Relative specifiers in source order. Code that does not parse reports its error where it loads. */
function relativeImports(code: string): Array<{ value: string; start: number; end: number }> {
	let program: Program;
	try {
		program = parse(code, { ecmaVersion: "latest", sourceType: "module" });
	} catch {
		return [];
	}
	const imports: Array<{ value: string; start: number; end: number }> = [];
	const add = ({ value, start, end }: Literal) => {
		if (isString(value) && RELATIVE.test(value)) {
			imports.push({ value, start, end });
		}
	};
	simple(program, {
		ImportDeclaration: ({ source }) => add(source),
		ExportNamedDeclaration: ({ source }) => source && add(source),
		ExportAllDeclaration: ({ source }) => add(source),
		ImportExpression({ source }) {
			if (source.type === "Literal") {
				add(source);
			}
		},
	});
	return imports.sort((a, b) => a.start - b.start);
}

function dataUrlText(url: string): string | null {
	const [, base64, data] = /^data:[^,]*?(;base64)?,([^]*)$/.exec(url) ?? [];
	if (data === undefined) {
		return null;
	}
	return base64
		? new TextDecoder().decode(Uint8Array.from(atob(data), (character) => character.charCodeAt(0)))
		: decodeURIComponent(data);
}
