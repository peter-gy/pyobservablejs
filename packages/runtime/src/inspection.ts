import { normalizeNotebook } from "./source";
import type { NormalizedNotebook, NotebookInput, NotebookOrigin, RuntimeProfile, SourceOptions } from "./source";
import type { Theme } from "./theme";
import { parseJavaScript, resolveImportDefault, transpileTemplate } from "@observablehq/notebook-kit";
import type { Cell } from "@observablehq/notebook-kit";
import { notebookReference, resolveNotebookReference, notebookSourceUrl } from "./import-code";
import { parseCell } from "@observablehq/parser";
import type { AnyNode, CallExpression, ImportDeclaration, ImportSpecifier } from "acorn";
import { attachmentName } from "./attachment-info";
import type { AttachmentInfo } from "./attachment-info";
import { isModuleMode } from "./cell-mode";
import { importedModules, moduleName } from "./local-modules";
import { freeze } from "./freeze";
import { analyzeNotebook } from "./graph";
import type { GraphEdge, NotebookAnalysis } from "./graph";
import { isArray, isObjectValue, isString } from "./value-kind";
import { runtimeValue } from "./values";
import { observableTemplateCell } from "./observable-template";

export type ImportBinding = Readonly<{ imported: string; local: string }>;
export type NotebookImport = Readonly<{
	kind: "static" | "dynamic";
	/** The specifier in the cell, or null for a computed one. */
	source: string | null;
	/** The URL that loads. A relative import keeps its path, which names an attachment. */
	resolved: string | null;
	bindings: ReadonlyArray<ImportBinding>;
	injections: ReadonlyArray<ImportBinding>;
}>;

/** One cell as its source defines it, with what static analysis finds in it. */
export type CellInspection = Readonly<{
	index: number;
	id: number;
	/** Empty for an anonymous cell. */
	key: string;
	mode: Cell["mode"];
	source: string;
	pinned: boolean;
	hidden: boolean;
	output: string | null;
	database: string | null;
	format: string | null;
	since: string | null;
	defines: ReadonlyArray<string>;
	references: ReadonlyArray<string>;
	/** Names that Observable Runtime defines for the cell, such as `viewof$x`. */
	runtimeOutputs: ReadonlyArray<string>;
	files: ReadonlyArray<string>;
	urls: ReadonlyArray<string>;
	databases: ReadonlyArray<string>;
	secrets: ReadonlyArray<string>;
	imports: ReadonlyArray<NotebookImport>;
	error: string | null;
}>;

export type NotebookInspection = Readonly<{
	title: string;
	/** The theme that the source names. */
	theme: Theme | null;
	runtimeProfile: RuntimeProfile;
	cells: ReadonlyArray<CellInspection>;
	/** Dependencies between cells, by cell id. */
	edges: ReadonlyArray<GraphEdge>;
	/** Files that the source or the host provides. */
	attachments: Readonly<Record<string, AttachmentInfo>>;
	/** Relative paths that cells and embedded modules import. */
	modules: ReadonlyArray<string>;
	/** Files and modules that the cells use and nothing provides. */
	missing: ReadonlyArray<string>;
}>;

export function inspectNotebook(source: NotebookInput, options: SourceOptions = {}): NotebookInspection {
	const normalized = normalizeNotebook(source, options);
	return inspectAnalysis(normalized, analyzeNotebook(normalized));
}

export function inspectAnalysis(normalized: NormalizedNotebook, analysis: NotebookAnalysis): NotebookInspection {
	const { notebook, theme, runtimeProfile, origin, attachments } = normalized;
	const cells = analysis.cells.map(({ cell, definition, graph }): CellInspection => {
		const found = definition
			? cellReferences(runtimeProfile === "observable" ? observableTemplateCell(cell) : cell, origin)
			: { imports: [], urls: [], files: [] };
		return {
			index: graph.index,
			id: cell.id,
			key: graph.key,
			mode: cell.mode,
			source: cell.value,
			pinned: cell.pinned,
			hidden: cell.hidden,
			output: cell.output ?? null,
			database: cell.database ?? null,
			format: cell.format ?? null,
			since: cell.since?.toJSON() ?? null,
			defines: graph.defines,
			references: graph.references,
			runtimeOutputs: graph.runtimeOutputs,
			...found,
			databases: [...(definition?.databases ?? [])],
			secrets: [...(definition?.secrets ?? [])],
			error: graph.error ?? null,
		};
	});
	const imported = cells.flatMap(({ imports }) =>
		imports.flatMap(({ source }) => (source && moduleName(source)) ?? []),
	);
	const modules = importedModules(imported, attachments);
	return freeze({
		title: notebook.title,
		theme,
		runtimeProfile,
		cells,
		edges: analysis.graph.edges,
		attachments,
		modules: [...modules],
		missing: [...new Set([...cells.flatMap(({ files }) => files), ...modules])].filter(
			(name) => !Object.hasOwn(attachments, name) && !URL.canParse(name),
		),
	});
}

type ObservableSpecifier = ImportSpecifier & { view?: boolean; mutable?: boolean };
type ParsedReferences = { body: AnyNode | null; files: Array<string> };
type ObservableImport = ImportDeclaration & { injections?: Array<ObservableSpecifier> };

function cellReferences(cell: Cell, origin?: NotebookOrigin) {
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
				imports.push({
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
				});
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
				imports.push({ kind: "dynamic", source, resolved, bindings: [], injections: [] });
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
