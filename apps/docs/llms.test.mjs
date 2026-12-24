import assert from "node:assert/strict";
import test from "node:test";

import remarkLiveCode, { RUN_META } from "./live-code.mjs";
import { cleanLlmsFullText, validateLlmsLinks } from "./llms.mjs";

void test("validates production-base links against Docusaurus routes", () => {
	const source = [
		"- [Quickstart](/pyobservablejs/guide/quickstart/)",
		"- [Reference](/pyobservablejs/reference/)",
	].join("\n");

	assert.doesNotThrow(() =>
		validateLlmsLinks(source, "/pyobservablejs/", ["/pyobservablejs/guide/quickstart/", "/pyobservablejs/reference/"]),
	);
	assert.throws(
		() =>
			validateLlmsLinks(source, "/another-base/", ["/pyobservablejs/guide/quickstart/", "/pyobservablejs/reference/"]),
		/configured base URL/,
	);
});

void test("keeps live examples as plain Python and drops site markup", () => {
	const source = [
		"```marimo-config",
		'requires-python = ">=3.11"',
		'dependencies = ["pyobservablejs"]',
		"```",
		"",
		"```python live",
		"value = 42",
		"```",
		"",
		"Continue with [the guide](guide/next.mdx), [details](guide/next.mdx#details), or [the source](https://example.test/source).",
	].join("\n");

	assert.equal(
		cleanLlmsFullText(source),
		[
			"```python",
			"value = 42",
			"```",
			"",
			"Continue with the guide, details, or [the source](https://example.test/source).",
		].join("\n"),
	);
});

void test("shows a live example and runs the same code", () => {
	const code = { type: "code", lang: "python", meta: "live", value: "value = 42" };
	const plain = { type: "code", lang: "python", meta: null, value: "value = 43" };
	const tree = { type: "root", children: [code, plain] };

	remarkLiveCode()(tree);

	assert.deepEqual(
		tree.children.map(({ meta, value }) => [meta, value]),
		[
			[null, "value = 42"],
			[RUN_META, "value = 42"],
			[null, "value = 43"],
		],
	);
});
