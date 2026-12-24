import { isNumber } from "@pyobservablejs/runtime/values";
import { errorDetails } from "@pyobservablejs/runtime";
import type { Diagnostic, NotebookState } from "@pyobservablejs/runtime";
import { readCaptureState } from "./model";
import { isRecord, resultKey } from "./model";
import type { AnyWidgetModel, WidgetModel, WireResult } from "./model";
import { createWireBudget, sameWireValue, encodeCellResult } from "@pyobservablejs/protocol";
import type { WireBudget, WireCell, WireReadback, WireValue } from "@pyobservablejs/protocol";

type ReadbackState = Omit<WireReadback, "revision">;
type CellReadback = WireCell;
/** The model fields that hold one complete readback. */
export type ReadbackFields = Pick<WidgetModel, "_readback" | `_result_${string}`>;
type ErrorPhase = CellReadback["errors"][number]["phase"];
type CachedCell = {
	revision: number;
	status: CellReadback["status"];
	available: WireBudget;
	remaining: WireBudget;
	value: CellReadback;
	diagnostics: ReadonlyArray<Diagnostic>;
};

// Hosts forward every save to the kernel, and marimo reruns the cells that use the view.
// Evaluation usually settles within this time, so its pending state never travels.
const PUBLISH_INTERVAL_MS = 50;

/**
 * Publishes evaluated cells to Python. Each cell has its own model field, which
 * travels only when the cell changes. `_readback` names the version of every
 * cell that belongs to one consistent state. Python asks for all of them again
 * when it lacks one, such as after another tab wrote the same model.
 */
export class ReadbackPublisher {
	readonly captureState: boolean;
	readonly #model: AnyWidgetModel;
	readonly #publisher = crypto.getRandomValues(new Uint32Array(4)).join("-");
	#transportRevision: number;
	#inputRevision: number | null;
	#generation = 0;
	#closed = false;
	#cells = new Map<string, CachedCell>();
	#published = new Map<string, WireResult>();
	#current: ReadbackState | undefined;
	#pending: ReadbackState | undefined;
	#timer: ReturnType<typeof setTimeout> | undefined;
	#due = 0;
	#publishedAt = -Infinity;

	constructor(
		model: AnyWidgetModel,
		signal: AbortSignal,
		private readonly diagnostics?: {
			update(errors: ReadonlyArray<Diagnostic>): void;
			fail(cause: unknown): void;
		},
	) {
		this.#model = model;
		this.captureState = readCaptureState(model);
		const current = model.get("_readback");
		this.#transportRevision = safeRevision(current?.revision) ?? 0;
		this.#inputRevision = safeRevision(current?.input_revision);
		const receive = (message: WireValue) => {
			if (isRecord(message) && message.type === "resend" && message.publisher === this.#publisher) {
				this.#resend();
			}
		};
		model.on("msg:custom", receive);
		signal.addEventListener(
			"abort",
			() => {
				model.off("msg:custom", receive);
				this.#closed = true;
				this.#generation += 1;
				this.#cells.clear();
				this.#pending = undefined;
				clearTimeout(this.#timer);
			},
			{ once: true },
		);
	}

	start(): (state: NotebookState) => void {
		const previous = this.#pending ?? this.#model.get("_readback");
		this.#pending = undefined;
		this.#cells.clear();
		const generation = ++this.#generation;
		const offset = (this.#inputRevision ?? -1) + 1;
		if (this.captureState && previous?.input_revision !== null && previous?.input_revision !== undefined) {
			const results = Object.fromEntries(
				Object.keys(previous.results).map((index) => [
					index,
					{
						revision: offset,
						status: "pending" as const,
						values: {},
						errors: [],
					},
				]),
			);
			const pending = Object.keys(results).length > 0;
			this.#enqueue({
				input_revision: offset,
				settled_revision: pending ? previous.settled_revision : offset,
				pending,
				results,
				errors: [],
			});
		}
		return (state) => {
			if (this.#closed || !this.captureState || generation !== this.#generation || state.inputRevision === null) {
				return;
			}
			const budget = createWireBudget();
			const cells = new Map<string, CachedCell>();
			const results = Object.fromEntries(
				Object.entries(state.results).map(([index, result]) => {
					const cell = this.#serializeCell(index, result, offset, budget);
					cells.set(index, cell);
					return [index, cell.value];
				}),
			);
			this.#cells = cells;
			this.diagnostics?.update([...cells.values()].flatMap((cell) => cell.diagnostics));
			this.#enqueue({
				input_revision: state.inputRevision + offset,
				settled_revision: state.settledRevision === null ? null : state.settledRevision + offset,
				pending: state.pending,
				results,
				errors: [...state.errors],
			});
		};
	}

	fail<Cause>(cause: Cause): void {
		if (this.#closed || !this.captureState) {
			return;
		}
		this.#generation += 1;
		this.#cells.clear();
		const revision = (this.#inputRevision ?? -1) + 1;
		this.#enqueue({
			input_revision: revision,
			settled_revision: revision,
			pending: false,
			results: {},
			errors: [structuredError(cause, "rendering")],
		});
	}

	/** Publish the current state and return its fields, for a reply that must not wait for the model. */
	snapshot(): ReadbackFields {
		this.#flush();
		const readback = this.#model.get("_readback");
		if (!readback) {
			throw new Error("View readback is unavailable");
		}
		const results = Array.from(this.#published, ([index, result]) => [resultKey(index), result] as const);
		return { _readback: readback, ...Object.fromEntries(results) };
	}

	#resend(): void {
		this.#published.clear();
		this.#pending ??= this.#current;
		this.#flush();
	}

	#flush(): void {
		clearTimeout(this.#timer);
		this.#timer = undefined;
		const pending = this.#pending;
		this.#pending = undefined;
		if (pending && !this.#closed) {
			this.#publishedAt = performance.now();
			try {
				this.#save(pending);
			} catch (error) {
				this.diagnostics?.fail(error);
			}
		}
	}

	#enqueue(state: ReadbackState): void {
		this.#inputRevision = state.input_revision;
		this.#pending = state;
		const now = performance.now();
		const due = state.pending ? now + PUBLISH_INTERVAL_MS : Math.max(now, this.#publishedAt + PUBLISH_INTERVAL_MS);
		this.#due = this.#timer === undefined ? due : Math.min(this.#due, due);
		clearTimeout(this.#timer);
		this.#timer = setTimeout(() => this.#flush(), this.#due - now);
	}

	#serializeCell(
		index: string,
		result: NotebookState["results"][number],
		offset: number,
		budget: WireBudget,
	): CachedCell {
		const cached = this.#cells.get(index);
		// Runtime cells publish pending before replacing captured values.
		// Budget-dependent summaries need the same capacity; empty cells consume none.
		if (
			cached?.revision === result.revision &&
			cached.status === result.status &&
			((cached.available.nodes === budget.nodes && cached.available.bytes === budget.bytes) ||
				(cached.available.nodes === cached.remaining.nodes && cached.available.bytes === cached.remaining.bytes))
		) {
			budget.nodes -= cached.available.nodes - cached.remaining.nodes;
			budget.bytes -= cached.available.bytes - cached.remaining.bytes;
			return cached;
		}
		const available = { ...budget };
		const inspected = this.#model.get("_inspection")?.value?.cells[Number(index)];
		const cell = inspected
			? { index: inspected.index, id: inspected.id, key: inspected.key, mode: inspected.mode, source: inspected.source }
			: undefined;
		const { value, diagnostics } = encodeCellResult(result, budget, { offset, cell, origin: "widget" });
		return {
			revision: result.revision,
			status: result.status,
			available,
			remaining: { ...budget },
			value,
			diagnostics,
		};
	}

	#save(state: ReadbackState): void {
		const publisher = this.#publisher;
		const version = this.#transportRevision + 1;
		const results: Record<string, number> = {};
		const changed: Array<[string, WireResult]> = [];
		for (const [index, cell] of Object.entries(state.results)) {
			const published = this.#published.get(index);
			const unchanged = published && sameWireValue(published, { publisher, version: published.version, ...cell });
			const result = unchanged ? published : { publisher, version, ...cell };
			results[index] = result.version;
			if (!unchanged) {
				changed.push([index, result]);
			}
		}
		const current = this.#model.get("_readback");
		const readback = { ...state, publisher, revision: version, results };
		if (current && sameWireValue({ ...current, revision: version }, readback)) {
			return;
		}
		this.#current = state;
		this.#transportRevision = version;
		for (const [index, result] of changed) {
			this.#published.set(index, result);
			this.#model.set(resultKey(index), result);
		}
		this.#model.set("_readback", readback);
		this.#model.save_changes();
	}
}

function safeRevision(value: number | null | undefined): number | null {
	return isNumber(value) && Number.isSafeInteger(value) && value >= 0 ? value : null;
}

function structuredError<Cause>(cause: Cause, phase: ErrorPhase): ReadbackState["errors"][number] {
	return { ...errorDetails(cause), phase };
}
