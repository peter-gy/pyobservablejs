// @ts-check

/** @type {import("@docusaurus/plugin-content-docs").SidebarsConfig} */
const sidebars = {
	guide: [
		{
			type: "category",
			label: "Get started",
			collapsed: false,
			link: {
				type: "generated-index",
				title: "Guide",
				slug: "/guide",
				description: "Build Observable notebooks in Python, display them, and connect them to your data.",
			},
			items: ["guide/quickstart", "guide/how-it-works"],
		},
		{
			type: "category",
			label: "Create a notebook",
			link: {
				type: "generated-index",
				title: "Create a notebook",
				slug: "/guide/create",
				description: "Write cells, add files and databases, or open a notebook you already have.",
			},
			items: [
				"guide/create/cells",
				"guide/create/files-and-modules",
				"guide/create/databases",
				"guide/create/notebook-kit-html",
				"guide/create/observable-notebooks",
			],
		},
		{
			type: "category",
			label: "Show it",
			link: {
				type: "generated-index",
				title: "Show it",
				slug: "/guide/display",
				description: "Display a notebook, pick the cells to show, and choose how it looks.",
			},
			items: ["guide/display/notebooks", "guide/display/cells", "guide/customize/themes-and-source"],
		},
		{
			type: "category",
			label: "Connect it to Python",
			link: {
				type: "generated-index",
				title: "Connect it to Python",
				slug: "/guide/connect",
				description: "Send values and dataframes to cells, and read their results back.",
			},
			items: [
				"guide/connect/python-values",
				"guide/connect/browser-results",
				"guide/connect/shared-inputs",
				"guide/connect/inspect-notebooks",
				"guide/connect/dependencies",
			],
		},
		{
			type: "category",
			label: "Use it elsewhere",
			link: {
				type: "generated-index",
				title: "Use it elsewhere",
				slug: "/guide/customize",
				description: "Run notebooks in scripts, save them as documents, and hand them to agents.",
			},
			items: ["guide/server", "guide/customize/export-html", "guide/agents"],
		},
		"guide/customize/browser-execution",
		"guide/troubleshooting",
	],
	examples: [
		{
			type: "category",
			label: "Examples",
			collapsed: false,
			link: { type: "doc", id: "examples/index" },
			items: [
				"examples/python-data-and-chart",
				"examples/python-and-browser-inputs",
				"examples/split-notebook-views",
				"examples/notebook-with-files",
			],
		},
	],
	reference: [
		{
			type: "category",
			label: "API reference",
			collapsed: false,
			items: ["reference/index"],
		},
		{
			type: "category",
			label: "Notebooks and cells",
			items: ["reference/notebook", "reference/notebook-view-and-cell", "reference/cell-helpers"],
		},
		{
			type: "category",
			label: "State and values",
			items: [
				"reference/variables-and-serialization",
				"reference/values-and-graph",
				"reference/data-access",
				"reference/errors",
				"reference/types",
			],
		},
		{
			type: "category",
			label: "Sources and presentation",
			items: ["reference/source-constructors", "reference/file-attachments", "reference/themes"],
		},
	],
};

export default sidebars;
