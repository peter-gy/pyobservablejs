import { transpile, transpileTemplate } from "@observablehq/notebook-kit";
import type { Cell } from "@observablehq/notebook-kit";
import type { RuntimeCellDefinition } from "./definition";

export function transpileObservableSql(cell: Cell): RuntimeCellDefinition {
	if (!cell.value.trim()) {
		return transpile({ ...cell, value: "" }, { resolveLocalImports: true });
	}
	const database = cell.database ?? "var:db";
	const source = databaseExpression(cell, database);
	// A variable names its table. A file names its table by its stem.
	const name = database.startsWith("var:") ? `, ${JSON.stringify(source)}` : "";
	const query = transpileTemplate(cell.value, `__query.sql(${source}, invalidation${name})`, true);
	const used = new Set(transpile({ ...cell, mode: "ojs", value: query }, { resolveLocalImports: true }).inputs);
	if (cell.output) {
		used.add(cell.output);
	}
	const fresh = (name: string) => {
		while (used.has(name)) {
			name += "_";
		}
		used.add(name);
		return name;
	};
	const result = fresh("_sqlResult");
	const rows = fresh("_sqlRows");
	const element = fresh("_sqlElement");
	const root = fresh("_sqlRoot");
	const value = `${cell.output ? `${cell.output} = ` : ""}{
${cell.hidden ? "" : `const ${element} = document.createElement("div"); ${root}.replaceChildren(${element});`}
const ${result} = await (${query});
for await (const ${rows} of Array.isArray(${result}) ? [${result}] : ${result}) {
${cell.hidden ? "" : `${element}.replaceChildren(Inputs.table(${rows}, {columns: ${columnNames(rows)}}));`}
yield ${rows};
}
}`;
	const definition = transpile({ ...cell, mode: "ojs", value }, { resolveLocalImports: true });
	return {
		...definition,
		inputs: definition.inputs?.filter((name) => name !== root),
		rootInput: cell.hidden ? undefined : definition.inputs?.indexOf(root),
		autodisplay: false,
		display: false,
	};
}

/** Columns by the result's schema, since a join can repeat a name that rows cannot list. */
function columnNames(rows: string): string {
	return `${rows}.schema && Array.from(new Set(${rows}.schema.map(({name}) => name)))`;
}

function databaseExpression(cell: Cell, database: string): string {
	if (database.startsWith("var:")) {
		return database.slice("var:".length);
	}
	if (database.startsWith("file:")) {
		return `FileAttachment(${JSON.stringify(database.slice("file:".length))})`;
	}
	return `DatabaseClient(${JSON.stringify(database)}, ${JSON.stringify({ id: cell.id, since: cell.since })})`;
}
