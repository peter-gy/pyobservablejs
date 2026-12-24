import { mountNotebook } from "@pyobservablejs/runtime";
import { encodeFrame } from "@pyobservablejs/protocol";
import { createService } from "./service";

// A PNG shows the notebook edge to edge, in its theme's colors.
const style = document.createElement("style");
style.textContent = `
	body { font: 16px/1.5 system-ui, sans-serif; margin: 0; }
	main > .pyobservablejs-notebook[data-theme] { border-radius: 0; padding: 1.25rem; }
`;
const root = document.createElement("main");
document.head.append(style);
document.body.append(root);
const service = createService(
	(message, buffers) => {
		const frame = encodeFrame(message, buffers);
		void fetch("/response", { method: "POST", body: frame }).catch((error: unknown) => {
			// Playwright reports the page console, the one channel left once a response fails.
			// oxlint-disable-next-line no-console
			console.error(error);
		});
	},
	(source, options) => mountNotebook(root, source, options),
);
export const receive = service.receive;
