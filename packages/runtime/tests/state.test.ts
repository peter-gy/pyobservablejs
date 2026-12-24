import { expect, test } from "vite-plus/test";
import { EvaluationState } from "../src/state";

test("a snapshot taken as the last cell finishes is settled", () => {
	const state = new EvaluationState(true, new AbortController().signal);
	const attempt = state.start();
	state.begin(attempt, new Set([0]));
	const token = state.beginCell(attempt, 0, "display", 1);
	expect(state.state).toMatchObject({ inputRevision: 0, settledRevision: null, pending: true });

	state.beginInput(attempt, new Set([0]));
	const latest = state.beginCell(attempt, 0, "display", 2);
	if (!token || !latest) {
		throw new Error("Expected evaluation tokens");
	}
	state.settleCell(latest, { status: "success", values: { answer: 42 }, errors: [] });

	expect(state.state).toMatchObject({ inputRevision: 1, settledRevision: 1, pending: false });
});
