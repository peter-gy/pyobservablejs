import type { CellSpec } from "@observablehq/notebook-kit";
import type { NotebookCellSpec } from "./source";
import { isObjectValue, isString } from "./value-kind";

/** The cell, file, or hosted database that a data node reads. */
type DataSource = { name: string; type?: string };
type Operand = { type?: string; value?: unknown };
type Channel = { type?: string; value?: unknown; reduce?: unknown };
type NodeData = {
	source?: DataSource;
	operations?: { filter?: Array<{ operands?: Array<Operand> }> | null; derive?: Array<{ value: string }> | null };
	config?: { [channel in (typeof CHANNELS)[number]]?: Channel | null } & { options?: object | null };
	display?: { mode?: string };
	/** Whether ObservableHQ's agent wrote the node. */
	agent?: boolean;
	attachments?: ReadonlyArray<object>;
	tool?: object;
};

/** One node of a classic ObservableHQ document. */
export type ClassicNode = Omit<Partial<CellSpec>, "id" | "mode"> & {
	id?: number | string;
	mode?: CellSpec["mode"] | "chart" | "table" | null;
	name?: string | null;
	data?: NodeData | null;
};

/** A cell of a document, whose id can be missing. */
export type UnnumberedCell = Omit<NotebookCellSpec, "id"> & { id?: number | string };

const IDENTIFIER = /^[\p{ID_Start}$_][\p{ID_Continue}$\u200C\u200D]*$/u;
const NAMED_TEMPLATES = new Set(["dot", "html", "md", "sql", "tex"]);
const CHANNELS = ["x", "y", "fx", "fy", "mark", "color", "size"] as const;

/** Compile a node to the cell that ObservableHQ runs for it. */
export function classicCell(node: ClassicNode): UnnumberedCell {
	const name = node.name && IDENTIFIER.test(node.name) ? node.name : undefined;
	const cell = { id: node.id, key: name, pinned: node.pinned === true, hidden: node.hidden === true };
	const shownOnlyAsData = node.data?.display?.mode === "none";
	switch (node.mode) {
		case "table":
			return {
				...cell,
				mode: "ojs",
				value: `${name ? `viewof ${name} = ` : ""}${tableProgram(node.data ?? {})}`,
				hidden: cell.hidden || shownOnlyAsData,
			};
		case "chart":
			return { ...cell, mode: "ojs", value: `${name ? `${name} = ` : ""}${chartProgram(node.data ?? {})}` };
		default: {
			// Hosted notebooks call Observable JavaScript `js`, which Notebook Kit keeps for modules.
			const mode = !node.mode || node.mode === "js" ? "ojs" : node.mode;
			return {
				...cell,
				mode,
				value: node.value ?? "",
				hidden: cell.hidden || (mode === "sql" && shownOnlyAsData),
				output: (NAMED_TEMPLATES.has(mode) && name) || node.output,
				database: mode === "sql" ? databaseAttribute(node) : undefined,
				format: node.format,
			};
		}
	}
}

/** The `database` attribute that names the data source of a SQL cell. */
function databaseAttribute({ database, data }: ClassicNode): string | undefined {
	if (database) {
		return `var:${database}`;
	}
	const source = data?.source;
	if (!source?.name) {
		return undefined;
	}
	if (source.type === "FileAttachment") {
		return `file:${source.name}`;
	}
	if (isHosted(source)) {
		return source.name;
	}
	return IDENTIFIER.test(source.name) ? `var:${source.name}` : undefined;
}

function tableProgram({ source, operations }: NodeData): string {
	const query = {
		from: { table: null },
		select: { columns: null },
		filter: [],
		sort: [],
		slice: { from: null, to: null },
		...operations,
	};
	const dates = (operations?.filter ?? []).flatMap(({ operands = [] }, filter) =>
		operands.flatMap(({ type, value }, operand) =>
			type === "date"
				? [`_operations.filter[${filter}].operands[${operand}].value = new Date(${JSON.stringify(value)});`]
				: [],
		),
	);
	const derived = (operations?.derive ?? []).map(
		({ value }, index) => `_operations.derive[${index}].value = (row) => (\n${value}\n);`,
	);
	const inputs = [sourceExpression(source), "_operations", "invalidation"];
	if (source?.name && (source.type ?? "cell") === "cell") {
		inputs.push(JSON.stringify(source.name));
	}
	return [
		"{",
		`const _operations = ${JSON.stringify(query)};`,
		...dates,
		...derived,
		`const _rows = await __query(${inputs.join(", ")});`,
		// A database streams its rows as an async iterator of growing arrays.
		"for await (const _page of Array.isArray(_rows) ? [_rows] : _rows) yield Inputs.table(_page, {columns: _page.schema && Array.from(new Set(_page.schema.map(({name}) => name)))});",
		"}",
	].join("\n");
}

function chartProgram({ source, config }: NodeData): string {
	const channels = CHANNELS.flatMap((name) => {
		const channel = config?.[name];
		if (!channel || (channel.type !== "field" && channel.type !== "constant")) {
			return [];
		}
		const { value = null, reduce } = channel;
		return [[name, reduce === undefined || reduce === null ? value : { value, reduce }] as const];
	}).filter(([, value]) => value !== null);
	if (!channels.length) {
		return "undefined";
	}
	const options = isObjectValue(config?.options) && Object.keys(config.options).length ? config.options : undefined;
	const marks = JSON.stringify(Object.fromEntries(channels));
	return `Plot.auto(await ${chartData(source)}, ${marks}).plot(${options ? JSON.stringify(options) : ""})`;
}

function chartData(source: DataSource | undefined): string {
	const expression = sourceExpression(source);
	if (source?.type !== "FileAttachment") {
		return expression;
	}
	const [, extension = "json"] = /\.(csv|tsv|arrow|parquet)$/i.exec(source.name) ?? [];
	const format = extension.toLowerCase();
	return `${expression}.${format}(${format === "csv" || format === "tsv" ? '{typed: "auto"}' : ""})`;
}

function sourceExpression(source: DataSource | undefined): string {
	if (!isString(source?.name) || !source.name) {
		return "[]";
	}
	if (source.type === "FileAttachment") {
		return `FileAttachment(${JSON.stringify(source.name)})`;
	}
	if (isHosted(source)) {
		return `DatabaseClient(${JSON.stringify(source.name)})`;
	}
	if (!IDENTIFIER.test(source.name)) {
		throw new Error(`A data cell reads a cell by its JavaScript name: ${source.name}`);
	}
	return source.name;
}

/** Whether the source is a database that the author connected on ObservableHQ. */
function isHosted({ type }: DataSource): boolean {
	return type === "DatabaseClient" || type === "database";
}
