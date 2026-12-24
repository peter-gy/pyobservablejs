import type { NotebookState } from "@pyobservablejs/runtime";
import { afterEach, beforeEach, expect, test, vi } from "vite-plus/test";
import { ReadbackPublisher } from "../src/readback";
import { createView, readbackValue } from "./testing";

beforeEach(() => {
	vi.useFakeTimers();
});

afterEach(() => {
	vi.useRealTimers();
});

test("shares the readback budget across cached empty cells and restores capacity after updates", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	const empty = { revision: 0, status: "pending" as const, values: {}, errors: [] };
	publish(snapshot({ 0: empty, 1: empty, 2: empty }));
	const text = "x".repeat(100_000);
	const results: NotebookState["results"] = {
		0: { revision: 0, status: "success", values: { first: text }, errors: [] },
		1: empty,
		2: { revision: 0, status: "success", values: { second: text, total: 42 }, errors: [] },
	};
	publish(snapshot(results));
	vi.advanceTimersByTime(50);
	expect(readbackValue(model).results[0]?.values.first).toBe(text);
	expect(readbackValue(model).results[2]?.values).toEqual({
		second: { __observablejs_type__: "summary", value: "String(100000)" },
		total: 42,
	});

	publish(snapshot({ ...results, 0: { revision: 1, status: "success", values: { first: "small" }, errors: [] } }, 1));
	vi.advanceTimersByTime(50);
	expect(readbackValue(model).results[2]?.values.second).toBe(text);
	controller.abort();
});

test("captures in-place changes when a cell reevaluates within an open revision", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	const value = { amount: 1 };
	const ready = { revision: 0, status: "success" as const, values: { value }, errors: [] };
	const pending = { revision: 0, status: "pending" as const, values: {}, errors: [] };
	publish(snapshot({ 0: ready, 1: pending }));
	value.amount = 2;
	publish(snapshot({ 0: ready, 1: { ...pending, status: "success", values: { other: 3 } } }));
	vi.advanceTimersByTime(50);
	expect(readbackValue(model).results[0]?.values.value).toEqual({ amount: 1 });
	publish(snapshot({ 0: pending, 1: pending }));
	publish(snapshot({ 0: ready, 1: pending }));
	vi.advanceTimersByTime(50);
	expect(readbackValue(model).results[0]?.values.value).toEqual({ amount: 2 });
	controller.abort();
});

function area(revision: number): NotebookState["results"][number] {
	return { revision, status: "success", values: { area: revision }, errors: [] };
}

function snapshot(results: NotebookState["results"], revision = 0): NotebookState {
	const pending = Object.values(results).some((result) => result.status === "pending");
	return {
		inputRevision: revision,
		settledRevision: pending ? null : revision,
		pending,
		graph: null,
		results,
		errors: [],
	};
}

test("captures values immediately and publishes one state for quick evaluations", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	const value = { amount: 1 };
	const pending = { revision: 0, status: "pending" as const, values: {}, errors: [] };
	publish(snapshot({ 0: pending }));
	vi.advanceTimersByTime(40);
	publish(snapshot({ 0: { ...pending, status: "success", values: { value } } }));
	value.amount = 9;
	expect(model.savedReadbacks()).toHaveLength(0);
	vi.advanceTimersByTime(0);
	expect(model.savedReadbacks()).toMatchObject([
		{ pending: false, results: { 0: { values: { value: { amount: 1 } } } } },
	]);
	controller.abort();
});

test("publishes a pending state for evaluations that take longer", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	const pending = { revision: 0, status: "pending" as const, values: {}, errors: [] };
	publish(snapshot({ 0: pending }));
	vi.advanceTimersByTime(30);
	publish(snapshot({ 0: pending }));
	vi.advanceTimersByTime(20);
	expect(model.savedReadbacks().map((state) => state.pending)).toEqual([true]);
	publish(snapshot({ 0: { ...pending, status: "success", values: { amount: 2 } } }));
	vi.advanceTimersByTime(50);
	expect(model.savedReadbacks().map((state) => state.pending)).toEqual([true, false]);
	controller.abort();
});

test("paces a stream of states and ends on the latest", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	for (let frame = 0; frame < 60; frame++) {
		publish(snapshot({ 0: { revision: frame, status: "success", values: { frame }, errors: [] } }, frame));
		vi.advanceTimersByTime(16);
	}
	vi.advanceTimersByTime(50);
	expect(model.savedReadbacks().length).toBeLessThanOrEqual(21);
	expect(readbackValue(model).results[0]?.values).toEqual({ frame: 59 });
	controller.abort();
});

test("sends a cell again only when it changes", () => {
	const model = createView();
	const controller = new AbortController();
	const publisher = new ReadbackPublisher(model, controller.signal);
	const publish = publisher.start();
	const written: Array<string> = [];
	const set = model.set.bind(model);
	model.set = (name, value) => {
		written.push(name);
		set(name, value);
	};
	const rows = { revision: 0, status: "success" as const, values: { rows: [{ x: 1 }] }, errors: [] };

	publish(snapshot({ 0: rows, 1: area(0) }));
	vi.advanceTimersByTime(50);
	expect(written.splice(0)).toEqual(["_result_0", "_result_1", "_readback"]);
	publish(snapshot({ 0: rows, 1: area(1) }, 1));
	vi.advanceTimersByTime(50);
	expect(written).toEqual(["_result_1", "_readback"]);

	expect(readbackValue(model).results).toMatchObject({
		0: { values: { rows: [{ x: 1 }] } },
		1: { values: { area: 1 } },
	});
	expect(Object.keys(publisher.snapshot())).toEqual(["_readback", "_result_0", "_result_1"]);
	controller.abort();
});

test("publishes every cell again when Python asks this tab for them", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	const other = new ReadbackPublisher(model, controller.signal).start();
	publish(snapshot({ 0: area(0), 1: area(0) }));
	vi.advanceTimersByTime(50);
	const publisher = model.get("_readback")!.publisher;
	other(snapshot({ 0: area(0), 1: area(0) }));
	vi.advanceTimersByTime(50);
	const saves = model.savedReadbacks().length;

	model.receiveCustom({ kind: "observablejs:access", protocol: 1, type: "resend", publisher });

	expect(model.savedReadbacks()).toHaveLength(saves + 1);
	expect(model.get("_readback")).toMatchObject({ publisher, results: { 0: 2, 1: 2 } });
	expect(model.get("_result_0")).toMatchObject({ publisher, version: 2, values: { area: 0 } });
	controller.abort();
	model.receiveCustom({ kind: "observablejs:access", protocol: 1, type: "resend", publisher });
	expect(model.savedReadbacks()).toHaveLength(saves + 1);
});

test("drops queued snapshots when the view closes", () => {
	const model = createView();
	const controller = new AbortController();
	const publish = new ReadbackPublisher(model, controller.signal).start();
	publish(snapshot({ 0: { revision: 0, status: "success", values: { amount: 1 }, errors: [] } }));
	controller.abort();
	vi.advanceTimersByTime(50);
	expect(model.savedReadbacks()).toHaveLength(0);
});

test("restarts from queued revision offsets and ignores obsolete callbacks", () => {
	const model = createView();
	const controller = new AbortController();
	const publisher = new ReadbackPublisher(model, controller.signal);
	const first = publisher.start();
	first(snapshot({ 0: { revision: 4, status: "success", values: { amount: 1 }, errors: [] } }, 4));
	const second = publisher.start();
	second(snapshot({ 0: { revision: 0, status: "success", values: { amount: 2 }, errors: [] } }));
	first(snapshot({ 0: { revision: 5, status: "success", values: { amount: 99 }, errors: [] } }, 5));
	vi.advanceTimersByTime(50);
	expect(model.savedReadbacks()).toHaveLength(1);
	expect(readbackValue(model)).toMatchObject({ input_revision: 5, results: { 0: { values: { amount: 2 } } } });
	controller.abort();
});

test("replaces queued results with the terminal failure", () => {
	const model = createView();
	const controller = new AbortController();
	const publisher = new ReadbackPublisher(model, controller.signal);
	const publish = publisher.start();
	publish(snapshot({ 0: { revision: 0, status: "success", values: { amount: 1 }, errors: [] } }));
	publisher.fail(new Error("mount failed"));
	publish(snapshot({ 0: { revision: 0, status: "success", values: { amount: 99 }, errors: [] } }));
	vi.advanceTimersByTime(50);
	expect(model.savedReadbacks()).toHaveLength(1);
	expect(readbackValue(model)).toMatchObject({ pending: false, results: {}, errors: [{ message: "mount failed" }] });
	controller.abort();
});
