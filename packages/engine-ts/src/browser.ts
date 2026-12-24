import { mountNotebook } from "@pyobservablejs/runtime";
import { encodeFrame } from "@pyobservablejs/protocol";
import { createService } from "./service";

const root = document.createElement("main");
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
