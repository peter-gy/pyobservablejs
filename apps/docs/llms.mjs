import { readFile, writeFile } from "node:fs/promises";
import path from "node:path";

import docusaurusPluginLlms from "docusaurus-plugin-llms";

const normalizeRoute = (value) => {
	const route = `/${value.replaceAll(/^\/+|\/+$/g, "")}`;
	return route === "/" ? route : route.replace(/\/+$/, "");
};

export function validateLlmsLinks(source, baseUrl, routesPaths) {
	const base = baseUrl === "/" ? "/" : `/${baseUrl.replaceAll(/^\/+|\/+$/g, "")}/`;
	const routes = new Set(routesPaths.map(normalizeRoute));
	const destinations = [...source.matchAll(/\]\(([^)]+)\)/g)].map((match) => match[1]);

	if (destinations.length === 0) {
		throw new Error("llms.txt contains no documentation links");
	}

	for (const destination of destinations) {
		if (!destination.startsWith(base)) {
			throw new Error(`llms.txt link does not use the configured base URL: ${destination}`);
		}
		const route = normalizeRoute(destination.split(/[?#]/, 1)[0]);
		if (!routes.has(route)) {
			throw new Error(`llms.txt link does not resolve to a Docusaurus route: ${destination}`);
		}
	}
}

export function cleanLlmsFullText(source) {
	return source
		.replaceAll(/^```marimo-config\r?\n[\s\S]*?^```[ \t]*(?:\r?\n|$)/gm, "")
		.replaceAll(/^```python live$/gm, "```python")
		.replaceAll(/\[([^\]]+)\]\((?!https?:\/\/|mailto:|#)[^)\r\n]*\.mdx(?:#[^)\r\n]*)?\)/g, "$1")
		.replaceAll(/\n{3,}/g, "\n\n")
		.trimStart();
}

export default function pyobservablejsLlms(context, options) {
	const plugin = docusaurusPluginLlms(context, options);

	return {
		name: "pyobservablejs-llms",
		async postBuild(props) {
			await plugin.postBuild(props);
			const indexPath = path.join(props.outDir, "llms.txt");
			const fullPath = path.join(props.outDir, "llms-full.txt");
			const [indexSource, fullSource] = await Promise.all([readFile(indexPath, "utf8"), readFile(fullPath, "utf8")]);
			validateLlmsLinks(indexSource, props.siteConfig.baseUrl, props.routesPaths);
			await writeFile(fullPath, cleanLlmsFullText(fullSource), "utf8");
		},
	};
}
