import type { RuntimeValue } from "@pyobservablejs/runtime";
import { expect, test, vi } from "vite-plus/test";
import { readResponse, reviveSyncedValue } from "@pyobservablejs/protocol";

function exact(data: RuntimeValue) {
	const response = readResponse({ cell: 0, name: "value", revision: 1, format: "native", data }, "json");
	if (!("data" in response.result)) {
		throw new Error("Expected an exact JSON response");
	}
	return response.result.data;
}

interface CyclicValue {
	self?: CyclicValue;
}

test("exact reads direct rendered elements to HTML and PNG output", () => {
	const react = { $$typeof: Symbol.for("react.transitional.element"), type: "b", key: null, props: {} };
	expect(() => exact(document.createElement("div"))).toThrow("Render its cell as HTML or PNG");
	expect(() => exact({ nested: react })).toThrow("Render its cell as HTML or PNG");
});

test.each([
	["a function", () => () => 1],
	["an instance of Uint8Array", () => new Uint8Array([1, 2])],
	["an array with extra properties (columns)", () => Object.assign([1, 2], { columns: ["value"] })],
	["an array with extra properties (0.5)", () => Object.assign([1], { "0.5": 2 })],
	["an object with symbol properties", () => ({ [Symbol("field")]: 3 })],
	[
		"a reference to itself",
		() => {
			const value: CyclicValue = {};
			value.self = value;
			return value;
		},
	],
] as const)("exact reads reject %s instead of losing information", (part, makeValue) => {
	expect(() => exact(makeValue())).toThrow(`Python has no equivalent for ${part}`);
});

test("exact reads reject accessors without invoking them", () => {
	const getter = vi.fn(() => 42);
	const value = Object.defineProperty({}, "answer", { enumerable: true, get: getter });
	expect(() => exact(value)).toThrow("a computed property (answer)");
	expect(getter).not.toHaveBeenCalled();
});

test("exact reads preserve reserved names, scalar tags, shared branches and sparse arrays", () => {
	const shared = Object.assign(Object.create(null), { __observablejs_type__: "summary", value: "authored" });
	const value = {
		shared,
		map: new Map([["key", shared]]),
		set: new Set([shared]),
		date: new Date("2026-09-17T00:00:00.000Z"),
		integer: 9_007_199_254_740_993n,
		numbers: [Number.NaN, Infinity, -Infinity, -0],
		sparse: Array.from({ length: 2 }),
	};
	// The transport carries JSON, unlike a structured clone.
	const json = JSON.stringify(exact(value));
	expect(reviveSyncedValue(JSON.parse(json))).toEqual(value);
	const sparse: Array<number> = [];
	sparse.length = 2;
	expect(reviveSyncedValue(exact(sparse))).toEqual([undefined, undefined]);
});

test("exact reads enforce their budget while expanding shared branches", () => {
	const sparse: Array<number> = [];
	sparse.length = 5000;
	expect(() => exact(Array.from({ length: 101 }, () => sparse))).toThrow("too large to read as Python objects");
	expect(() => exact("x".repeat(3_000_000))).toThrow("too large to read as Python objects");
});

test("exact reads reject custom prototypes instead of discarding their behavior", () => {
	class CustomRecord {
		value = 42;
	}
	class CustomDate extends Date {}
	expect(() => exact(new CustomRecord())).toThrow("an instance of CustomRecord");
	expect(() => exact(new CustomDate("2026-09-17"))).toThrow("an instance of CustomDate");
});

test("exact reads keep the entries of Map and Set subclasses", () => {
	class InternMap extends Map<string, number> {
		constructor(entries: Array<[string, number]>) {
			super(entries);
			Object.defineProperty(this, "_intern", { value: new Map() });
		}
	}
	class InternSet extends Set<number> {}
	expect(reviveSyncedValue(exact(new InternMap([["north", 4]])))).toEqual(new Map([["north", 4]]));
	expect(reviveSyncedValue(exact(new InternSet([1, 2])))).toEqual(new Set([1, 2]));
});
