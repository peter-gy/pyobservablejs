import { expect, test } from "./fixture";

test("loads one copy of the browser code for every view of a page", async ({ page }) => {
	const requested: Array<string> = [];
	page.on("request", (request) => {
		const body = request.postData() ?? "";
		if (body.includes("anywidget-bundle:request")) {
			requested.push(...(body.match(/chunks\/[\w.-]+\.js/g) ?? []));
		}
	});
	await page.goto("/");
	await expect(page.getByLabel("Full Python state")).toHaveText("ready total=5");
	await expect(page.getByLabel("Focused Python state")).toHaveText("ready total=5");
	await expect(page.getByLabel("Imported Python state")).toHaveText("ready sum=10");

	expect(requested).toContain("chunks/app.js");
	const repeated = requested.filter((path, index) => requested.indexOf(path) !== index);
	expect(repeated).toEqual([]);
});
