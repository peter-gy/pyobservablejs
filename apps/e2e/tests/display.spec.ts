import { expect, test } from "./fixture";

test("marimo displays a notebook as a cell output", async ({ page }) => {
	await page.goto("/?display=1");
	const level = page.getByRole("slider", { name: "Level", exact: true });
	await expect(page.getByText("Level 4 of 10", { exact: true })).toBeVisible();
	await level.press("ArrowRight");
	await expect(page.getByText("Level 5 of 10", { exact: true })).toBeVisible();
	await page.getByRole("button", { name: "Raise limit", exact: true }).click();
	await expect(page.getByText("Level 5 of 20", { exact: true })).toBeVisible();
});
