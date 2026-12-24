import { expect, test } from "./fixture";

test.use({ baseURL: "http://127.0.0.1:27346" });

test("derives compiled module exports with aliases and view bindings", async ({ page }) => {
	await page.goto("/?scenario=compiled-imports");
	const result = page.getByLabel("Compiled exports", { exact: true });
	await expect(result).toHaveText("Q:override / true / view-control / styles");
	await page.getByRole("button", { name: "Update compiled import", exact: true }).click();
	await expect(result).toHaveText("Q:updated / true / view-control / styles");
});

test("keeps React state across variable updates and unmounts components on disposal", async ({ page, baseURL }) => {
	await page.route("https://esm.sh/**", (route) =>
		route.fulfill({
			contentType: "text/javascript",
			headers: { "access-control-allow-origin": "*" },
			body: `export * from "${baseURL}/esm${new URL(route.request().url()).pathname}.ts";`,
		}),
	);
	await page.goto("/?scenario=react");
	await expect(page.getByLabel("Committed at ready", { exact: true })).toHaveText("Total 0, step 1");
	const counter = page.getByRole("region", { name: "React notebook", exact: true }).getByRole("button");
	await counter.click();
	await expect(counter).toHaveText("Total 1, step 1");
	await page.getByRole("button", { name: "Change step", exact: true }).click();
	await expect(counter).toHaveText("Total 1, step 5");
	await counter.click();
	await expect(counter).toHaveText("Total 6, step 5");
	await expect(page.getByLabel("Unmounted components", { exact: true })).toHaveText("0");
	await page.getByRole("button", { name: "Dispose React notebook", exact: true }).click();
	await expect(page.getByLabel("Unmounted components", { exact: true })).toHaveText("1");
	await expect(counter).toHaveCount(0);
});

test("renders native SQL results through Notebook Kit table display", async ({ page }) => {
	await page.goto("/?scenario=sql");
	const tables = page.getByRole("region", { name: "SQL notebook", exact: true }).getByRole("table");
	await expect(tables).toHaveCount(1);
	await expect(tables.getByRole("cell", { name: "7", exact: true })).toBeVisible();
	await page.getByRole("button", { name: "Update SQL amount", exact: true }).click();
	await expect(tables.getByRole("cell", { name: "11", exact: true })).toBeVisible();
	await expect(tables).toHaveCount(1);
});

test("mounts source with hidden dependencies and preserves native JavaScript identities", async ({ page }) => {
	await page.goto("/");
	await expect(page.getByLabel("Native result")).toHaveText("21 on 2026-01-02, missing=true");
	await expect(page.getByText("Native DOM element", { exact: true })).toBeVisible();
	await expect(page.getByLabel("Native identity")).toHaveText("All native identities preserved");
	await expect(page.getByLabel("Selection graph")).toHaveText("Graph cells: 1, 2. Result cells: 1.");
	await expect(page.locator("#cell-1")).toBeHidden();
});

test("updates and releases injected variables while distinguishing browser input events", async ({ page }) => {
	await page.goto("/?scenario=inputs");
	await expect(page.getByLabel("Input state")).toHaveText("Settled total=6");
	await page.getByRole("button", { name: "Inject multiplier", exact: true }).click();
	await expect(page.getByLabel("Total", { exact: true })).toHaveText("10");
	await page.getByRole("slider", { name: "Amount", exact: true }).press("End");
	await expect(page.getByLabel("Input events")).toHaveText("1 interactions: amount=10");
	await expect(page.getByLabel("Input state")).toHaveText("Settled total=50");
	await page.getByRole("button", { name: "Set input programmatically", exact: true }).click();
	await expect(page.getByLabel("Input state")).toHaveText("Settled total=20");
	await expect(page.getByLabel("Input events")).toHaveText("1 interactions: amount=10");
	await page.getByRole("button", { name: "Restore authored variables", exact: true }).click();
	await expect(page.getByLabel("Input state")).toHaveText("Settled total=12");
});

test("preserves native date values through browser and programmatic input", async ({ page }) => {
	await page.goto("/?scenario=native-inputs");
	await page.getByLabel("Day", { exact: true }).fill("2025-03-04");
	await expect(page.getByLabel("day event", { exact: true })).toHaveText("Date:2025-03-04");
	await expect(page.getByLabel("day value", { exact: true })).toHaveText("Date:2025-03-04");
	await page.getByRole("button", { name: "Set day", exact: true }).click();
	await expect(page.getByLabel("day value", { exact: true })).toHaveText("Date:2025-05-06");
	await expect(page.getByLabel("day event", { exact: true })).toHaveText("Date:2025-03-04");
	await page.getByRole("button", { name: "Clear day", exact: true }).click();
	await expect(page.getByLabel("day value", { exact: true })).toHaveText("null");
	await expect(page.getByLabel("Day", { exact: true })).toHaveValue("");
});

test("preserves native files and file lists while allowing variable ownership", async ({ page }) => {
	await page.goto("/?scenario=native-inputs");
	await page.getByLabel("Upload", { exact: true }).setInputFiles({
		name: "sample.txt",
		mimeType: "text/plain",
		buffer: Buffer.from("sample"),
	});
	await expect(page.getByLabel("upload event", { exact: true })).toHaveText("File:sample.txt:6");
	await expect(page.getByLabel("upload value", { exact: true })).toHaveText("File:sample.txt:6");
	await page.getByLabel("Uploads", { exact: true }).setInputFiles([
		{ name: "first.txt", mimeType: "text/plain", buffer: Buffer.from("one") },
		{ name: "second.txt", mimeType: "text/plain", buffer: Buffer.from("two") },
	]);
	await expect(page.getByLabel("uploads event", { exact: true })).toHaveText("FileList:first.txt,second.txt");
	await expect(page.getByLabel("uploads value", { exact: true })).toHaveText("FileList:first.txt,second.txt");
	await page.getByRole("button", { name: "Inject file", exact: true }).click();
	await expect(page.getByLabel("upload value", { exact: true })).toHaveText("File:injected.txt:6");
	await expect(page.getByLabel("Upload", { exact: true })).toHaveValue(/sample\.txt$/);
	await expect(page.getByLabel("upload event", { exact: true })).toHaveText("File:sample.txt:6");
});

test("publishes native button and checkbox clicks", async ({ page }) => {
	await page.goto("/?scenario=native-inputs");
	await page.getByRole("button", { name: "Count click", exact: true }).click();
	await expect(page.getByLabel("action event", { exact: true })).toHaveText("1");
	await expect(page.getByLabel("action value", { exact: true })).toHaveText("1");
	await page.getByLabel("Enabled", { exact: true }).check();
	await expect(page.getByLabel("enabled event", { exact: true })).toHaveText("true");
	await expect(page.getByLabel("enabled value", { exact: true })).toHaveText("true");
});

test("installs complete notebook and source styles within a shadow root", async ({ page }) => {
	await page.goto("/?scenario=shadow");
	await expect(page.getByRole("heading", { name: "Inside the shadow root", exact: true })).toBeVisible();
	const source = page.getByLabel("JavaScript source", { exact: true });
	await expect(source).toBeVisible();
	await expect(source).toHaveCSS("white-space", "pre");
	await expect(source).toHaveCSS("overflow-x", "auto");
	await expect(source).toHaveCSS("font-family", /monospace/);
	await expect(page.locator(".pyobservablejs-notebook")).toHaveCSS("color-scheme", "dark");
	await expect(page.locator(".pyobservablejs-notebook")).toHaveCSS("box-sizing", "border-box");
});

test("keeps notebook typography and follows a page that resets browser defaults", async ({ page }) => {
	await page.goto("/?scenario=reset-host");
	const root = page.locator(".pyobservablejs-notebook");
	const heading = page.getByRole("heading", { name: "Report", exact: true });
	await expect(heading).toHaveCSS("font-size", "32px");
	await expect(heading).toHaveCSS("font-weight", "700");
	await expect(heading).toHaveCSS("font-family", "Verdana");
	await expect(page.getByRole("list").first()).toHaveCSS("list-style-type", "disc");
	await expect(page.getByRole("list").last()).toHaveCSS("list-style-type", "lower-alpha");
	await expect(page.getByText("Hidden note", { exact: true })).toBeHidden();
	await expect(page.getByRole("cell", { name: "Red cell", exact: true })).toHaveCSS(
		"background-color",
		"rgb(255, 0, 0)",
	);
	await expect(page.getByText("inline", { exact: true })).toHaveCSS("font-family", /monospace/);
	await expect(page.getByRole("button", { name: "Plain", exact: true })).not.toHaveCSS("border-top-width", "0px");
	await expect(page.getByRole("heading", { name: "Author heading", exact: true })).toHaveCSS("color", "rgb(1, 2, 3)");
	await expect(page.locator(".pyobservablejs-cell").nth(1)).toHaveCSS("margin-top", "-16px");
	await expect(page.getByRole("alert")).toHaveCSS("color", "rgb(255, 128, 128)");

	await expect(root).toHaveCSS("color-scheme", "dark");
	await expect(root).toHaveCSS("color", "rgb(230, 230, 230)");
	await expect(root).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
	await expect(root).toHaveCSS("--theme-background", "rgb(24, 28, 26)");
	await page.getByRole("button", { name: "Lighten page", exact: true }).click();
	await expect(root).toHaveCSS("color-scheme", "light");
	await expect(root).toHaveCSS("--theme-background", "rgb(250, 250, 250)");
	await expect(page.getByRole("alert")).toHaveCSS("color", "rgb(200, 16, 46)");

	await page.getByRole("button", { name: "Use midnight", exact: true }).click();
	await expect(root).toHaveCSS("color-scheme", "dark");
	await expect(root).not.toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
	await expect(heading).toBeVisible();
});

test("matches a page whose colors changed while the notebook was hidden", async ({ page }) => {
	await page.goto("/?scenario=hidden-host");
	const root = page.locator(".pyobservablejs-notebook");
	await expect(root).toHaveCSS("color-scheme", "light");
	await page.getByRole("button", { name: "Darken and show", exact: true }).click();
	await expect(root).toHaveCSS("color-scheme", "dark");
	await expect(root).toHaveCSS("--theme-background", "rgb(24, 28, 26)");
});

test("reads any page color and waits for one that fades", async ({ page }) => {
	await page.goto("/?scenario=hidden-host");
	const host = page.getByRole("region", { name: "Hidden host", includeHidden: true });
	const root = page.locator(".pyobservablejs-notebook");
	await host.evaluate((element) => {
		element.style.cssText = "background: rgb(0, 0, 0); color: oklch(0.95 0 0)";
		element.removeAttribute("hidden");
	});
	await expect(root).toHaveCSS("color-scheme", "dark");
	await expect(root).toHaveCSS("--theme-background", "rgb(0, 0, 0)");
	await host.evaluate((element) => {
		element.style.transition = "background-color 300ms";
		element.style.backgroundColor = "rgb(250, 250, 250)";
		element.style.color = "rgb(20, 20, 20)";
	});
	await expect(root).toHaveCSS("color-scheme", "light");
	await expect(root).toHaveCSS("--theme-background", "rgb(250, 250, 250)");
});

test("cancels pending work, permits remount, and keeps sibling disposal independent", async ({ page }) => {
	await page.goto("/?scenario=lifecycle");
	await expect(page.getByLabel("Async evaluation")).toHaveText("Started");
	await expect(page.getByLabel("Sibling value")).toHaveText("Independent");
	await page.getByRole("button", { name: "Cancel and remount", exact: true }).click();
	await expect(page.getByText("Replacement mount", { exact: true })).toBeVisible();
	await page.getByRole("button", { name: "Resolve cancelled work", exact: true }).click();
	await expect(page.getByLabel("Sibling value")).toHaveText("Still independent");
	await expect(page.getByLabel("Sibling state")).toHaveText("Settled");
	await expect(page.getByLabel("Cancelled publications")).toHaveText("0");
	await expect(page.getByText("Stale output", { exact: true })).toHaveCount(0);
	await page.getByRole("button", { name: "Dispose sibling", exact: true }).click();
	await expect(page.getByRole("region", { name: "Sibling notebook", exact: true })).toBeEmpty();
	await expect(page.getByText("Replacement mount", { exact: true })).toBeVisible();
});

test("measures and resizes narrow notebook roots", async ({ page }) => {
	await page.goto("/?scenario=width");
	await expect(page.getByLabel("Notebook width", { exact: true })).toHaveText("240.5");
	await page.getByRole("button", { name: "Resize notebook", exact: true }).click();
	await expect(page.getByLabel("Notebook width", { exact: true })).toHaveText("180.25");
	await page.getByRole("button", { name: "Dispose notebook", exact: true }).click();
	await expect(page.getByRole("region", { name: "Responsive notebook", exact: true })).toBeEmpty();
});
