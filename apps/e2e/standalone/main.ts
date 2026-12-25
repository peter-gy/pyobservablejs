import { isNumber, isObjectValue } from "@pyobservablejs/runtime/values";
import type { RuntimeValue } from "@pyobservablejs/runtime/values";
import { mountNotebook } from "@pyobservablejs/runtime";
import type { NotebookInput, NotebookState } from "@pyobservablejs/runtime";

const app = document.querySelector<HTMLElement>("#app") ?? document.body;

function region(name: string): HTMLElement {
	const element = document.createElement("section");
	element.setAttribute("aria-label", name);
	app.append(element);
	return element;
}

function status(name: string): HTMLOutputElement {
	const element = document.createElement("output");
	element.setAttribute("aria-label", name);
	app.append(element);
	return element;
}

function button(label: string, action: () => void): void {
	const element = document.createElement("button");
	element.textContent = label;
	element.addEventListener("click", action);
	app.append(element);
}

function transform(value: number): number {
	return value * 3;
}

function nativeValues(): void {
	const identity = status("Native identity");
	const graph = status("Selection graph");
	const items = new Map([["count", 7]]);
	const moment = new Date("2026-01-02T00:00:00Z");
	const node = document.createElement("strong");
	node.textContent = "Native DOM element";
	const source = `<notebook>
  <script id="1" type="module">const subtotal = transform(items.get("count"));</script>
  <script id="2" type="module">
    const received = {transform, items, moment, node, missing};
    display(html\`<output aria-label="Native result">\${subtotal} on \${moment.toISOString().slice(0, 10)}, missing=\${missing === undefined}</output>\`);
    display(node);
  </script>
  <script id="3" type="module">throw new Error("Unselected cell must not evaluate");</script>
</notebook>`;
	mountNotebook(region("Native notebook"), source, {
		variables: { transform, items, moment, node, missing: undefined },
		selection: [1],
		onState(state) {
			if (state.pending) {
				return;
			}
			const received = state.results[1]?.values.received;
			identity.textContent =
				isObjectValue(received) &&
				"transform" in received &&
				received.transform === transform &&
				"items" in received &&
				"moment" in received &&
				"node" in received &&
				"missing" in received &&
				received.items === items &&
				received.moment === moment &&
				received.node === node &&
				Object.hasOwn(received, "missing") &&
				received.missing === undefined
					? "All native identities preserved"
					: "Native identity mismatch";
			graph.textContent = `Graph cells: ${state.graph?.cells.map((cell) => cell.id).join(", ")}. Result cells: ${Object.keys(state.results).join(", ")}.`;
		},
	});
}

function inputs(): void {
	const events = status("Input events");
	const stateStatus = status("Input state");
	let eventCount = 0;
	events.textContent = "0 interactions";
	const notebook = mountNotebook(
		region("Input notebook"),
		{
			cells: [
				{
					id: 1,
					mode: "ojs",
					value:
						'viewof amount = Object.assign(document.createElement("input"), {type: "range", min: "0", max: "10", value: "2", ariaLabel: "Amount"})',
				},
				{ id: 2, value: "const multiplier = 3;" },
				{
					id: 3,
					value: 'const total = amount * multiplier; display(html`<output aria-label="Total">${total}</output>`);',
				},
			],
		},
		{
			onInput(name, value) {
				if (isNumber(value)) {
					events.textContent = `${++eventCount} interactions: ${name}=${value}`;
				}
			},
			onState(state) {
				const total = state.results[2]?.values.total;
				stateStatus.textContent = !state.pending && isNumber(total) ? `Settled total=${total}` : "Evaluating";
			},
		},
	);
	button("Inject multiplier", () => notebook.updateVariables({ multiplier: 5 }));
	button("Restore authored variables", () => notebook.replaceVariables({}));
	button("Set input programmatically", () => notebook.setInputs({ amount: 4 }));
}

function nativeInputs(): void {
	const names = ["day", "upload", "uploads", "action", "enabled"] as const;
	const events = new Map(names.map((name) => [name, status(`${name} event`)]));
	const values = names.map((name) => status(`${name} value`));
	for (const output of events.values()) {
		output.textContent = "No events";
	}
	const notebook = mountNotebook(
		region("Native input notebook"),
		{
			cells: [
				{
					id: 1,
					mode: "ojs",
					value:
						'viewof day = Object.assign(document.createElement("input"), {type: "date", value: "2025-01-02", ariaLabel: "Day"})',
				},
				{
					id: 2,
					mode: "ojs",
					value: 'viewof upload = Object.assign(document.createElement("input"), {type: "file", ariaLabel: "Upload"})',
				},
				{
					id: 3,
					mode: "ojs",
					value:
						'viewof uploads = Object.assign(document.createElement("input"), {type: "file", multiple: true, ariaLabel: "Uploads"})',
				},
				{
					id: 4,
					mode: "ojs",
					value:
						'viewof action = {const button = Object.assign(document.createElement("button"), {type: "button", value: "0", textContent: "Count click"}); button.onclick = () => button.value = String(Number(button.value) + 1); return button;}',
				},
				{
					id: 5,
					mode: "ojs",
					value:
						'viewof enabled = Object.assign(document.createElement("input"), {type: "checkbox", ariaLabel: "Enabled"})',
				},
			],
		},
		{
			onInput(name, value) {
				for (const [key, output] of events) {
					if (key === name) {
						output.textContent = describeInput(value);
					}
				}
			},
			onState(state) {
				for (const [index, name] of names.entries()) {
					values[index].textContent = describeInput(state.results[index]?.values[name]);
				}
			},
		},
	);
	button("Set day", () => notebook.setInputs({ day: new Date("2025-05-06T12:00:00Z") }));
	button("Clear day", () => notebook.setInputs({ day: null }));
	button("Inject file", () => notebook.updateVariables({ upload: new File(["native"], "injected.txt") }));
}

function describeInput(value: RuntimeValue): string {
	if (value instanceof Date) {
		return `Date:${value.toISOString().slice(0, 10)}`;
	}
	if (value instanceof File) {
		return `File:${value.name}:${value.size}`;
	}
	if (value instanceof FileList) {
		return `FileList:${Array.from(value, (file) => file.name).join(",")}`;
	}
	if (isObjectValue(value)) {
		return "Unexpected object";
	}
	return String(value);
}

/** A page that resets browser defaults, styles bare elements, and turns dark without declaring a color scheme. */
function resetHost(): void {
	const host = region("Reset host");
	host.style.cssText = "background: rgb(24, 28, 26); color: rgb(230, 230, 230); font-family: Verdana; padding: 24px";
	const shadow = host.attachShadow({ mode: "open" });
	const styles = new CSSStyleSheet();
	styles.replaceSync(`
		@layer base {
			* { border: 0 solid; box-sizing: border-box; margin: 0; padding: 0; }
			h1, h2, h3 { font-size: inherit; font-weight: inherit; }
			ul, ol { list-style: none; }
			button, input { background: transparent; border-radius: 0; }
		}
		code { font-family: var(--monospace-font); }
		pre { line-height: 125%; }
	`);
	shadow.adoptedStyleSheets = [styles];
	const target = document.createElement("div");
	shadow.append(target);
	const mounted = mountNotebook(target, {
		cells: [
			{ id: 1, mode: "md", value: "# Report\n\n- first\n- second\n\nSome `inline` code." },
			{ id: 2, mode: "js", value: "const empty = 1;" },
			{
				id: 3,
				mode: "html",
				value: `<style>h2 { color: rgb(1, 2, 3); }</style><h2>Author heading</h2><button aria-label="Plain">Go</button>
					<p hidden>Hidden note</p><ol type="a"><li>Lettered</li></ol>
					<table><tr><td bgcolor="#ff0000">Red cell</td></tr></table>`,
			},
			{ id: 4, mode: "js", value: "const = 1;" },
		],
	});
	button("Lighten page", () => {
		host.style.background = "rgb(250, 250, 250)";
		host.style.color = "rgb(20, 20, 20)";
	});
	button("Use midnight", () => mounted.setTheme("midnight"));
}

/** A page that hides its notebook, as tabs do, while the page's colors change. */
function hiddenHost(): void {
	const host = region("Hidden host");
	host.hidden = true;
	const target = document.createElement("div");
	host.append(target);
	mountNotebook(target, { cells: [{ id: 1, mode: "md", value: "# Report" }] });
	button("Darken and show", () => {
		host.style.cssText = "background: rgb(24, 28, 26); color: rgb(230, 230, 230)";
		host.hidden = false;
	});
}

function shadowStyles(): void {
	const host = region("Shadow notebook host");
	const shadow = host.attachShadow({ mode: "open" });
	const target = document.createElement("div");
	shadow.append(target);
	mountNotebook(
		target,
		{
			theme: "midnight",
			cells: [
				{ id: 1, mode: "md", value: "# Inside the shadow root\n\nStyled notebook content." },
				{ id: 2, value: "const answer = 42;", pinned: true },
			],
		},
		{ showSource: true },
	);
}

function lifecycle(): void {
	const started = status("Async evaluation");
	const cancelled = status("Cancelled publications");
	const siblingStatus = status("Sibling state");
	const cancellation = new AbortController();
	const target = region("Cancelled notebook");
	let release!: (value: string) => void;
	const gate = new Promise<string>((resolve) => {
		release = resolve;
	});
	let publications = 0;
	let frozenPublications = 0;
	mountNotebook(
		target,
		{
			cells: [{ id: 1, value: "started(); const result = await wait(); display(result);" }],
		},
		{
			signal: cancellation.signal,
			variables: {
				wait: () => gate,
				started: () => {
					started.textContent = "Started";
				},
			},
			onState() {
				publications += 1;
				cancelled.textContent = String(publications - frozenPublications);
			},
		},
	);
	const siblingSpec: NotebookInput = {
		cells: [{ id: 1, value: 'display(html`<output aria-label="Sibling value">${value}</output>`);' }],
	};
	const sibling = mountNotebook(region("Sibling notebook"), siblingSpec, {
		variables: { value: "Independent" },
		onState(state: NotebookState) {
			siblingStatus.textContent = state.pending ? "Evaluating" : "Settled";
		},
	});
	button("Cancel and remount", () => {
		cancellation.abort();
		frozenPublications = publications;
		cancelled.textContent = "0";
		mountNotebook(target, { cells: [{ id: 2, mode: "md", value: "Replacement mount" }] });
	});
	button("Resolve cancelled work", () => {
		release("Stale output");
		sibling.updateVariables({ value: "Still independent" });
	});
	button("Dispose sibling", () => {
		sibling.dispose();
		sibling.dispose();
	});
}

function sqlTable(): void {
	const notebook = mountNotebook(
		region("SQL notebook"),
		{ cells: [{ id: 1, mode: "sql", value: "SELECT ${amount} AS value", output: "rows" }] },
		{
			variables: {
				amount: 7,
				db: { sql: (_strings: ReadonlyArray<string>, value: number) => [{ value }] },
			},
		},
	);
	button("Update SQL amount", () => notebook.updateVariables({ amount: 11 }));
}

function compiledImports(): void {
	const source = `export default function define(runtime) {
		const main = runtime.module();
		main.define("renderSnippet", [], () => "default");
		main.define("Q", ["renderSnippet"], value => "Q:" + value);
		main.define("viewof showAll", [], () => "view-control");
		main.define("showAll", ["viewof showAll"], () => true);
		main.define("styles", [], () => "styles");
		return main;
	}`;
	const result = status("Compiled exports");
	const notebook = mountNotebook(
		region("Compiled notebook"),
		{
			cells: [
				{
					id: 1,
					mode: "ojs",
					value: `import {Q, viewof showAll, styles as themeStyles} with {override as renderSnippet} from "data:text/javascript,${encodeURIComponent(source)}"`,
				},
			],
		},
		{
			variables: { override: "override" },
			onState(state) {
				if (state.pending) {
					return;
				}
				const values = state.results[0]?.values;
				result.textContent = [values?.Q, values?.showAll, values?.["viewof$showAll"], values?.themeStyles]
					.map(describeInput)
					.join(" / ");
			},
		},
	);
	button("Update compiled import", () => notebook.updateVariables({ override: "updated" }));
}

function reactCells(): void {
	const committed = status("Committed at ready");
	const unmounted = status("Unmounted components");
	unmounted.textContent = "0";
	const target = region("React notebook");
	const notebook = mountNotebook(
		target,
		{
			cells: [
				{
					id: 1,
					mode: "tsx",
					value: `function Counter({step}: {step: number}) {
	const [total, setTotal] = React.useState<number>(0);
	React.useEffect(() => unmounted, []);
	return <button onClick={() => setTotal(total + step)}>Total {total}, step {step}</button>;
}`,
				},
				{ id: 2, mode: "tsx", value: "<Counter step={step} />" },
			],
		},
		{
			variables: {
				step: 1,
				unmounted: () => {
					unmounted.textContent = String(Number(unmounted.textContent) + 1);
				},
			},
		},
	);
	void notebook.ready().then(() => {
		committed.textContent = target.textContent;
	});
	button("Change step", () => notebook.updateVariables({ step: 5 }));
	button("Dispose React notebook", () => notebook.dispose());
}

function responsiveWidth(): void {
	const target = region("Responsive notebook");
	target.style.width = "240.5px";
	const width = status("Notebook width");
	const notebook = mountNotebook(
		target,
		{ cells: [{ id: 1, value: "const measured = width;", hidden: true }] },
		{
			onState(state) {
				const measured = state.results[0]?.values.measured;
				if (!state.pending && isNumber(measured)) {
					width.textContent = String(measured);
				}
			},
		},
	);
	button("Resize notebook", () => {
		target.style.width = "180.25px";
	});
	button("Dispose notebook", () => {
		notebook.dispose();
	});
}

switch (new URLSearchParams(location.search).get("scenario")) {
	case "compiled-imports":
		compiledImports();
		break;
	case "react":
		reactCells();
		break;
	case "sql":
		sqlTable();
		break;
	case "width":
		responsiveWidth();
		break;
	case "inputs":
		inputs();
		break;
	case "native-inputs":
		nativeInputs();
		break;
	case "hidden-host":
		hiddenHost();
		break;
	case "reset-host":
		resetHost();
		break;
	case "shadow":
		shadowStyles();
		break;
	case "lifecycle":
		lifecycle();
		break;
	default:
		nativeValues();
}
