import { toNotebook } from "@observablehq/notebook-kit";
import type { CellSpec } from "@observablehq/notebook-kit";
import { classicCell } from "./classic-cells";
import type { ClassicNode, UnnumberedCell } from "./classic-cells";
import { restoreLanguages } from "./languages";
import type { AttachmentInfo } from "./attachment-info";
import type { NormalizedNotebook, NotebookCellSpec } from "./source";
import { NOTEBOOK_THEMES } from "./theme";
import type { Theme, ThemePair } from "./theme";
import { isArray, isObjectValue, isString } from "./value-kind";

type Resolution = { type: string; specifier: string; value: string };
type ClassicFile = { name: string; download_url: string; mime_type?: string; size?: number; create_time?: string };
type NativeFile = { name: string; href: string; type?: string; size?: number; lastModified?: number };
type NativeCell = Omit<CellSpec, "id"> & { id?: number };

/** What ObservableHQ stores of a notebook, with classic `nodes` or Notebook Kit `cells`. */
type DocumentBody = {
	title?: string;
	nodes?: ReadonlyArray<ClassicNode>;
	cells?: ReadonlyArray<NativeCell>;
	files?: ReadonlyArray<ClassicFile | NativeFile>;
	/** Version of the standard library: `"1"` is the classic one. */
	stdlib?: string;
	/** A theme name, or `light-dark(…)` around two. */
	theme?: string | ThemePair;
};

/** A record of the ObservableHQ document API, or the data of a public notebook page. */
export type ObservableDocument = DocumentBody & {
	id?: string;
	version?: number;
	resolutions?: ReadonlyArray<Resolution>;
	body?: DocumentBody;
};

/** ObservableHQ's names of the cell languages that its records replace with `js`. */
const LOST_LANGUAGES = ["dot", "mjs", "ts", "tsx"] as const;

/** Read an ObservableHQ document into a definition with one cell for each of its nodes. */
export function readObservableDocument(document: ObservableDocument): NormalizedNotebook {
	const { id, version, title, body = document, ...record } = withoutNulls(document);
	const { nodes, cells, files = [], ...settings } = withoutNulls(body);
	if (isArray(nodes) === isArray(cells)) {
		throw new Error("An ObservableHQ document has either nodes or cells");
	}
	const lost = new Set(Object.keys(resolved(record, "unsupported_mode")));
	// ObservableHQ records the library and the theme as resolutions of this type.
	const { stdlib = nodes ? "1" : "2", theme } = { ...resolved(record, "stdlib"), ...settings };
	if (stdlib !== "1" && stdlib !== "2") {
		throw new Error(`Unknown Observable standard library: ${stdlib}`);
	}
	const specs = withIds(nodes ? classicCells(nodes, lost) : (cells ?? []).map(nativeCell));
	return {
		notebook: restoreLanguages(
			toNotebook({ title: settings.title || title || undefined, cells: specs }),
			LOST_LANGUAGES.filter((language) => lost.has(language)),
		),
		keys: distinctKeys(specs),
		theme: readTheme(theme),
		runtimeProfile: stdlib === "1" ? "observable" : "notebook-kit",
		origin: {
			id,
			version,
			format: nodes ? "classic" : "notebook-kit",
			resolutions: resolved(record, "notebook"),
		},
		attachments: Object.fromEntries(files.map((file) => attachment(withoutNulls(file)))),
	};
}

/** Records spell out absent fields as null, which defaults and Notebook Kit take for values. */
function withoutNulls<Fields extends object>(record: Fields): Fields {
	if (!isObjectValue(record)) {
		throw new Error("An ObservableHQ document consists of objects");
	}
	// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The declared fields allow no null.
	return Object.fromEntries(Object.entries(record).filter(([, value]) => value !== null)) as Fields;
}

/** Values of one type of resolution, by specifier. */
function resolved({ resolutions = [] }: Pick<ObservableDocument, "resolutions">, type: string): Record<string, string> {
	const records = resolutions.filter((resolution) => resolution.type === type);
	return Object.fromEntries(records.map(({ specifier, value }) => [specifier, value]));
}

function classicCells(nodes: ReadonlyArray<ClassicNode>, lost: ReadonlySet<string>): Array<UnnumberedCell> {
	const hasChat = lost.has("chat") || lost.has("think");
	return nodes.flatMap((node) => (hasChat && isAgentMessage(node) ? [] : [classicCell(withoutNulls(node))]));
}

function nativeCell(record: NativeCell): UnnumberedCell {
	const { pinned = false, output, ...cell } = withoutNulls(record);
	return { ...cell, pinned, output: output || undefined };
}

/** Check the sources, and number the cells that carry no id, such as the unsaved cells of a page. */
function withIds(cells: ReadonlyArray<UnnumberedCell>): Array<NotebookCellSpec> {
	const used = new Set(cells.map(({ id }) => Number(id)));
	let next = 1;
	return cells.map(({ id, value, ...cell }) => {
		if (value !== undefined && !isString(value)) {
			throw new Error("A cell of an ObservableHQ document has its source as text");
		}
		if (Number.isInteger(Number(id)) && Number(id) > 0) {
			return { ...cell, value, id: Number(id) };
		}
		while (used.has(next)) {
			next++;
		}
		return { ...cell, value, id: next++ };
	});
}

/** Names identify cells. Authors reuse some, which evaluation reports, so the first cell keeps the key. */
function distinctKeys(cells: ReadonlyArray<NotebookCellSpec>): Array<string> {
	const keys = new Set<string>();
	return cells.map(({ id, key }) => {
		const distinct = key && !keys.has(key) ? key : `cell-${id}`;
		keys.add(distinct);
		return distinct;
	});
}

function attachment(file: ClassicFile | NativeFile): [string, AttachmentInfo] {
	const { name, size } = file;
	const url = "href" in file ? file.href : file.download_url;
	if (!isString(url) || !isString(name)) {
		throw new Error("A file of an ObservableHQ document has a name and a URL");
	}
	if ("href" in file) {
		return [name, { url, mimeType: file.type, size, lastModified: file.lastModified }];
	}
	const created = Date.parse(file.create_time ?? "");
	return [name, { url, mimeType: file.mime_type, size, lastModified: Number.isNaN(created) ? undefined : created }];
}

/** A theme that this version knows. Others follow the page, like a notebook without a theme. */
function readTheme(theme: DocumentBody["theme"]): Theme | null {
	const [, light = theme, dark = light] = (isString(theme) && /^light-dark\(([\w-]+),\s*([\w-]+)\)$/.exec(theme)) || [];
	const pair = isObjectValue(theme) ? theme : { light, dark };
	const [day, night] = [pair.light, pair.dark].map((name) => NOTEBOOK_THEMES.find((known) => known === name));
	return day && night ? (day === night ? day : { light: day, dark: night }) : null;
}

const KEYWORDS =
	"async|await|break|case|class|const|continue|debugger|delete|do|else|export|extends|finally|for|function|if|import|in|instanceof|interface|let|mutable|new|return|static|switch|throw|try|type|typeof|var|view|viewof|void|while|with|yield";
// Prose puts two words next to each other, which code does only after a keyword.
const WORD = String.raw`[\p{L}\p{N}_'’-]+`;
const PROSE = new RegExp(
	String.raw`^[\s#>*_"'“${"`"}(\-]*(?!(?:${KEYWORDS})(?![\p{L}\p{N}_]))${WORD}[,:;.*_"${"`"}”)]*\s+(?!(?:in|instanceof)(?![\p{L}\p{N}_]))[\p{L}\p{N}_(“"'${"`"}*\[$~–\-]`,
	"u",
);

/**
 * Tell a message of the chat with ObservableHQ's agent from a cell. Both are
 * nodes with the `js` mode. A message holds prose, and describes its author and
 * attachments instead of a tool call.
 */
function isAgentMessage({ mode, data, value }: ClassicNode): boolean {
	if ((mode || "js") !== "js" || !isObjectValue(data)) {
		return false;
	}
	const fields = Object.keys(data);
	return "attachments" in data || (fields.length === 1 && fields[0] === "agent" && PROSE.test(value ?? ""));
}
