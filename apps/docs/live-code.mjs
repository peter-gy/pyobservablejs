// Authors write each live example once, as a `python live` fence. Readers get a
// highlighted code block followed by the cell that mdx-marimo runs in the page.
const LIVE = "live";

export const RUN_META = "marimo echo=false server-output=false";

export default function remarkLiveCode() {
	return (tree) => {
		tree.children = tree.children.flatMap((node) =>
			node.type === "code" && node.lang === "python" && node.meta === LIVE
				? [
						{ ...node, meta: null },
						{ ...node, meta: RUN_META },
					]
				: [node],
		);
	};
}
