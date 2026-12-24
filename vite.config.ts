import cloudflare from "@cloudflare/oxlint-config/vite-plus";
import { defineConfig } from "vite-plus";

const ignoredPaths = [
	"**/*.har",
	"**/*.html",
	"dist/**",
	"packages/*/dist/**",
	"packages/engine-rust/bundle/**",
	"packages/pyobservablejs/src/observablejs/static/**",
	"apps/docs/.docusaurus/**",
	"apps/docs/build/**",
	"apps/e2e/test-results/**",
	"apps/e2e/playwright-report/**",
];

export default defineConfig({
	fmt: {
		ignorePatterns: ignoredPaths,
		printWidth: 120,
		semi: true,
		useTabs: true,
	},
	lint: {
		extends: [cloudflare],
		categories: {
			correctness: "error",
			perf: "error",
		},
		env: cloudflare.env,
		ignorePatterns: [...cloudflare.ignorePatterns, ...ignoredPaths],
		jsPlugins: [{ name: "vite-plus", specifier: "vite-plus/oxlint-plugin" }],
		options: { denyWarnings: true },
		rules: {
			// Callback fields across the runtime and anywidget APIs are context-free.
			// Treating them as methods creates false positives on every handoff.
			"typescript/unbound-method": "off",
			// The runtime classifies arbitrary values from notebooks. Native classes such
			// as Map, Date, and Element have no structural test.
			"@nkzw/no-instanceof": "off",
			"vite-plus/prefer-vite-plus-imports": "error",
			// Some tests assert by waiting for a value.
			"vitest/expect-expect": ["error", { assertFunctionNames: ["expect", "waitFor"] }],
			// Most mocks here record calls without a signature worth declaring.
			"vitest/require-mock-type-parameters": "off",
		},
		overrides: [
			{
				files: ["packages/engine-rust/src/bootstrap.js"],
				globals: { Deno: "readonly" },
			},
			{
				files: ["packages/runtime/src/definition.ts"],
				rules: {
					// Notebook Kit supplies compiled cell bodies as function source.
					"typescript/no-implied-eval": "off",
				},
			},
			{
				files: ["packages/protocol/src/values.ts", "packages/runtime/src/views.ts"],
				rules: {
					// These boundaries deliberately apply JavaScript's string coercion to
					// primitive wire values and form-control values.
					"typescript/no-base-to-string": "off",
				},
			},
			{
				files: ["packages/widget/**"],
				rules: {
					"no-restricted-imports": ["error", { patterns: ["@observablehq/*"] }],
				},
			},
			{
				files: ["packages/runtime/**"],
				rules: {
					"no-restricted-imports": [
						"error",
						{
							patterns: [
								"anywidget-bundle",
								"anywidget-bundle/*",
								"@pyobservablejs/widget",
								"@pyobservablejs/widget/*",
								"@anywidget/types",
								"@pyobservablejs/python",
								"@pyobservablejs/protocol",
								"@pyobservablejs/protocol/*",
								"@pyobservablejs/engine-ts",
								"@pyobservablejs/engine-ts/*",
							],
						},
					],
				},
			},
		],
	},
	run: {
		cache: true,
		tasks: {
			"docs-build": {
				command: "node_modules/.bin/docusaurus build",
				cwd: "apps/docs",
				cache: {
					env: ["BASE_PATH", "GITHUB_ACTIONS", "GITHUB_PAGES_BASE_PATH", "UV_CONFIG_FILE", "UV_NO_DEFAULT_GROUPS"],
				},
			},
		},
	},
});
