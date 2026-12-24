import { normalizeNotebook } from "./source";
import type { Theme } from "./themes";
import { parseJavaScript, resolveImportDefault, transpileTemplate } from "@observablehq/notebook-kit";
import type { Cell, Notebook, NotebookSpec } from "@observablehq/notebook-kit";
import type { NotebookOrigin } from "./source";
import { notebookReference, resolveNotebookReference, notebookSourceUrl } from "./import-code";
import { parseCell } from "@observablehq/parser";
import type { AnyNode, CallExpression, ImportDeclaration, ImportSpecifier } from "acorn";
import { attachmentName } from "./attachment-info";
import type { AttachmentInfo } from "./attachment-info";
import { isModuleMode } from "./cell-mode";
import type { RuntimeProfile } from "./source";
import { analyzeNotebook } from "./graph";
import type { CellGraph, NotebookAnalysis, NotebookGraph } from "./graph";
import { isArray, isObjectValue, isString } from "./value-kind";
import { runtimeValue } from "./values";
import { observableTemplateCell } from "./observable-template";

export type ImportBinding = Readonly<{ imported: string; local: string }>;
export type NotebookImport = Readonly<{
	cell: number;
	kind: "static" | "dynamic";
	source: string | null;
	resolved: string | null;
	bindings: ReadonlyArray<ImportBinding>;
	injections: ReadonlyArray<ImportBinding>;
}>;
export type CellInspection = CellGraph &
	Readonly<{
		source: string;
		pinned: boolean;
		hidden: boolean;
		files: ReadonlyArray<string>;
		urls: ReadonlyArray<string>;
		databases: ReadonlyArray<string>;
		secrets: ReadonlyArray<string>;
	}>;
export type AttachmentInspection = Readonly<{
	name: string;
	url: string | null;
	mimeType?: string;
	size?: number;
	lastModified?: number;
	cells: ReadonlyArray<number>;
}>;
export type InspectOptions = {
	origin?: NotebookOrigin;
	keys?: ReadonlyArray<string>;
	attachments?: Readonly<Record<string, AttachmentInfo>>;
	runtimeProfile?: RuntimeProfile;
};
export type NotebookInspection = Readonly<{
	title: string;
	/** The theme that the source names. */
	theme: Theme | null;
	runtimeProfile: RuntimeProfile;
	cells: ReadonlyArray<CellInspection>;
	graph: NotebookGraph;
	attachments: ReadonlyArray<AttachmentInspection>;
	imports: ReadonlyArray<NotebookImport>;
}>;

export function inspectNotebook(source: string | NotebookSpec, options: InspectOptions = {}): NotebookInspection {
	const normalized = normalizeNotebook(source, options);
	const { notebook, theme, runtimeProfile, origin } = normalized;
	return inspectAnalysis(notebook, analyzeNotebook(notebook, options.keys, runtimeProfile), {
		...options,
		theme,
		runtimeProfile,
		origin,
	});
}

export function inspectAnalysis(
	notebook: Notebook,
	analysis: NotebookAnalysis,
	options: InspectOptions & Pick<NotebookInspection, "theme">,
): NotebookInspection {
	const imports: Array<NotebookImport> = [];
	const cells = analysis.cells.map(({ cell, definition, graph }, index) => {
		const references = definition
			? cellReferences(
					options.runtimeProfile === "observable" ? observableTemplateCell(cell) : cell,
					index,
					options.origin,
				)
			: { imports: [], urls: [], files: [] };
		imports.push(...references.imports);
		return Object.freeze({
			...graph,
			key: options.keys?.[index] ?? graph.key,
			defines: Object.freeze([...graph.defines]),
			references: Object.freeze([...graph.references]),
			outputs: Object.freeze([...graph.outputs]),
			runtimeOutputs: Object.freeze([...graph.runtimeOutputs]),
			source: cell.value,
			pinned: cell.pinned,
			hidden: cell.hidden,
			files: Object.freeze(references.files),
			urls: Object.freeze(references.urls),
			databases: Object.freeze([...(definition?.databases ?? [])]),
			secrets: Object.freeze([...(definition?.secrets ?? [])]),
		});
	});
	const registered = new Map(
		Object.entries(options.attachments ?? {}).map(([name, info]) => [attachmentName(name), info]),
	);
	const fileCells = new Map<string, Array<number>>(Array.from(registered.keys(), (name) => [name, []]));
	for (const cell of cells) {
		for (const name of cell.files) {
			const indexes = fileCells.get(name);
			if (indexes) {
				indexes.push(cell.index);
			} else {
				fileCells.set(name, [cell.index]);
			}
		}
	}
	const attachments = Array.from(fileCells, ([name, indexes]) =>
		Object.freeze({
			name,
			url: /^(https?:|data:)/.test(name) ? name : null,
			...registered.get(name),
			cells: Object.freeze(indexes),
		}),
	);
	return Object.freeze({
		title: notebook.title,
		theme: isObjectValue(options.theme) ? Object.freeze({ ...options.theme }) : options.theme,
		runtimeProfile: options.runtimeProfile ?? "notebook-kit",
		cells: Object.freeze(cells),
		graph: Object.freeze({
			cells: Object.freeze(
				cells.map(
					({
						source: _source,
						pinned: _pinned,
						hidden: _hidden,
						files: _files,
						urls: _urls,
						databases: _databases,
						secrets: _secrets,
						...cell
					}) => Object.freeze(cell),
				),
			),
			edges: Object.freeze(analysis.graph.edges.map((edge) => Object.freeze({ ...edge }))),
		}),
		attachments: Object.freeze(attachments),
		imports: Object.freeze(imports),
	});
}

type ObservableSpecifier = ImportSpecifier & { view?: boolean; mutable?: boolean };
type ParsedReferences = { body: AnyNode | null; files: Array<string> };
type ObservableImport = ImportDeclaration & { injections?: Array<ObservableSpecifier> };

function cellReferences(cell: Cell, index: number, origin?: NotebookOrigin) {
	const resolve = (source: string) => {
		const resolved = resolveImportDefault(source);
		const reference = notebookReference(resolved);
		return reference === null ? resolved : notebookSourceUrl(resolveNotebookReference(reference, origin));
	};
	const { body, files } = parseReferences(cell);
	const imports: Array<NotebookImport> = [];
	const urls = new Set<string>();
	if (body) {
		walkSyntax(body, (node) => {
			if (node.type === "CallExpression") {
				const url = requestUrl(node);
				if (url !== null) {
					urls.add(url);
				}
			} else if (node.type === "ImportDeclaration") {
				if ("importKind" in node && node.importKind === "type") {
					return;
				}
				const source = String(node.source.value);
				const resolved = resolve(cell.mode === "ojs" && !/^\w+:/.test(source) ? `observable:${source}` : source);
				// SAFETY: Observable's import AST extends Acorn with view, mutable, and injection bindings.
				const observable = node as ObservableImport;
				imports.push(
					freezeImport({
						cell: index,
						kind: "static",
						source,
						resolved,
						bindings: node.specifiers
							.filter((specifier) => !("importKind" in specifier) || specifier.importKind !== "type")
							.map((specifier) => {
								if (specifier.type === "ImportNamespaceSpecifier") {
									return { imported: "*", local: specifier.local.name };
								}
								if (specifier.type === "ImportDefaultSpecifier") {
									return { imported: "default", local: specifier.local.name };
								}
								return importBinding(specifier);
							}),
						injections: observable.injections?.map(importBinding) ?? [],
					}),
				);
			} else if (node.type === "ImportExpression") {
				const source = constantString(node.source);
				let resolved = source;
				if (source !== null) {
					if (cell.mode !== "ojs") {
						resolved = resolve(source);
					} else if (!/^(\w+:|\.?\.?\/)/.test(source)) {
						resolved = resolve(`npm:${source}`);
					}
				}
				imports.push(freezeImport({ cell: index, kind: "dynamic", source, resolved, bindings: [], injections: [] }));
			}
		});
	}
	return { imports, urls: [...urls], files: [...new Set(files.map(attachmentName))] };
}

/** Parse the authored source, or the template that Notebook Kit compiles for it. */
function parseReferences(cell: Cell): ParsedReferences {
	if (cell.mode === "ojs") {
		const { body, fileAttachments } = parseCell(cell.value);
		return { body, files: [...fileAttachments.keys()] };
	}
	const { body, files } = isModuleMode(cell.mode)
		? parseJavaScript(cell.value, cell.mode)
		: parseJavaScript(transpileTemplate(cell));
	return { body, files: files.map((file) => file.argument) };
}

/** The constant URL of a `fetch` or `d3` loader call. */
function requestUrl({ callee, arguments: [argument] }: CallExpression): string | null {
	const loads =
		callee.type === "Identifier"
			? callee.name === "fetch"
			: callee.type === "MemberExpression" &&
				callee.object.type === "Identifier" &&
				callee.object.name === "d3" &&
				!callee.computed &&
				callee.property.type === "Identifier" &&
				["csv", "tsv", "json", "text", "xml"].includes(callee.property.name);
	return loads && argument ? constantString(argument) : null;
}

function constantString(node: AnyNode): string | null {
	if (node.type === "Literal") {
		return isString(node.value) ? node.value : null;
	}
	if (node.type === "BinaryExpression" && node.operator === "+") {
		const left = constantString(node.left);
		const right = constantString(node.right);
		return left === null || right === null ? null : left + right;
	}
	if (node.type === "TemplateLiteral") {
		let value = node.quasis[0]?.value.cooked;
		if (!isString(value)) {
			return null;
		}
		for (let index = 0; index < node.expressions.length; index++) {
			const part = constantString(node.expressions[index]);
			const suffix = node.quasis[index + 1]?.value.cooked;
			if (part === null || !isString(suffix)) {
				return null;
			}
			value += part + suffix;
		}
		return value;
	}
	return null;
}

function importBinding(specifier: ObservableSpecifier): ImportBinding {
	const prefix = specifier.view ? "viewof " : specifier.mutable ? "mutable " : "";
	const imported =
		specifier.imported.type === "Identifier" ? specifier.imported.name : String(specifier.imported.value);
	return { imported: prefix + imported, local: prefix + specifier.local.name };
}

function freezeImport(value: NotebookImport): NotebookImport {
	return Object.freeze({
		...value,
		bindings: Object.freeze(value.bindings.map((binding) => Object.freeze(binding))),
		injections: Object.freeze(value.injections.map((binding) => Object.freeze(binding))),
	});
}

/** Visit executable nodes in source order, including parser extensions such as JSX. */
function walkSyntax(node: AnyNode, visit: (node: AnyNode) => void): void {
	const type: string = node.type;
	// Ambient modules and namespaces are erased with their imports.
	if (type === "TSModuleDeclaration") {
		return;
	}
	visit(node);
	for (const property of Object.values(node).map(runtimeValue)) {
		for (const child of isArray(property) ? property : [property]) {
			if (isSyntaxNode(child)) {
				walkSyntax(child, visit);
			}
		}
	}
}

function isSyntaxNode<Value>(value: Value): value is Value & AnyNode {
	return isObjectValue(value) && "type" in value && isString(value.type) && "start" in value;
}
