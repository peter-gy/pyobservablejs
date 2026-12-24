import type { NotebookTheme } from "@observablehq/notebook-kit";
import globalCss from "@observablehq/notebook-kit/global.css?inline";
import inspectorCss from "@observablehq/notebook-kit/inspector.css?inline";
import highlightCss from "@observablehq/notebook-kit/highlight.css?inline";
import plotCss from "@observablehq/notebook-kit/plot.css?inline";
import themeAirCss from "@observablehq/notebook-kit/theme-air.css?inline";
import themeCoffeeCss from "@observablehq/notebook-kit/theme-coffee.css?inline";
import themeCottonCss from "@observablehq/notebook-kit/theme-cotton.css?inline";
import themeDeepSpaceCss from "@observablehq/notebook-kit/theme-deep-space.css?inline";
import themeGlacierCss from "@observablehq/notebook-kit/theme-glacier.css?inline";
import themeInkCss from "@observablehq/notebook-kit/theme-ink.css?inline";
import themeMidnightCss from "@observablehq/notebook-kit/theme-midnight.css?inline";
import themeNearMidnightCss from "@observablehq/notebook-kit/theme-near-midnight.css?inline";
import themeOceanFloorCss from "@observablehq/notebook-kit/theme-ocean-floor.css?inline";
import themeParchmentCss from "@observablehq/notebook-kit/theme-parchment.css?inline";
import themeSlateCss from "@observablehq/notebook-kit/theme-slate.css?inline";
import themeStarkCss from "@observablehq/notebook-kit/theme-stark.css?inline";
import themeSunFadedCss from "@observablehq/notebook-kit/theme-sun-faded.css?inline";
import inputsCss from "@observablehq/inputs/dist/index.css?inline";
import { isString } from "./value-kind";
import baseCss from "./styles/base.css?inline";
import hostCss from "./styles/host.css?inline";
import inputsThemeCss from "./styles/inputs.css?inline";
import notebookCss from "./styles/notebook.css?inline";

/** One theme, or a pair that the color scheme around the notebook selects from. */
export type Theme = NotebookTheme | ThemePair;
type ThemePair = Readonly<{ light: NotebookTheme; dark: NotebookTheme }>;

export const NOTEBOOK_THEMES = [
	"air",
	"coffee",
	"cotton",
	"deep-space",
	"glacier",
	"ink",
	"midnight",
	"near-midnight",
	"ocean-floor",
	"parchment",
	"slate",
	"stark",
	"sun-faded",
] as const satisfies ReadonlyArray<NotebookTheme>;

const THEME_CSS = {
	air: themeAirCss,
	coffee: themeCoffeeCss,
	cotton: themeCottonCss,
	"deep-space": themeDeepSpaceCss,
	glacier: themeGlacierCss,
	ink: themeInkCss,
	midnight: themeMidnightCss,
	"near-midnight": themeNearMidnightCss,
	"ocean-floor": themeOceanFloorCss,
	parchment: themeParchmentCss,
	slate: themeSlateCss,
	stark: themeStarkCss,
	"sun-faded": themeSunFadedCss,
} satisfies Record<NotebookTheme, string>;

/** Accent and syntax colors for a notebook that names no theme. */
const HOST_THEME = { light: "air", dark: "near-midnight" } as const satisfies Theme;

/**
 * Style a notebook root until the signal aborts. A null theme continues the
 * page around the notebook. Returns a function that changes the theme.
 */
export function styleNotebook(
	root: HTMLElement,
	initial: Theme | null,
	signal: AbortSignal,
): (theme: Theme | null) => void {
	installStyle(root, "notebook", notebookStyles);
	const update = followHost(root, signal);
	const setTheme = (theme: Theme | null) => {
		const name = themeName(theme);
		installStyle(root, name, () => themeRule(name, theme));
		root.dataset.theme = name;
		update(theme);
	};
	setTheme(initial);
	return setTheme;
}

/** Returns a function that gives the root its page's colors and scheme, except under a theme that sets its own. */
function followHost(root: HTMLElement, signal: AbortSignal): (theme: Theme | null) => void {
	const document = root.ownerDocument;
	const view = document.defaultView;
	const host = root.parentElement;
	if (!view || !host) {
		return () => {};
	}
	let current: Theme | null = null;
	const update = () => {
		if (signal.aborted) {
			return;
		}
		const style = view.getComputedStyle(host);
		const scheme = style.getPropertyValue("color-scheme");
		// JupyterLab turns dark without declaring a color scheme, so its text color decides.
		const undeclared = !scheme || scheme === "normal" ? textScheme(style.color, document) : null;
		root.style.setProperty("color-scheme", !current || isPair(current) ? undeclared : null);
		// Notebook Kit sets tables and inputs in this font.
		root.style.setProperty("--sans-serif", style.fontFamily);
		root.style.setProperty("--pyobservablejs-host-foreground", current ? null : style.color);
		root.style.setProperty("--pyobservablejs-host-background", current ? null : pageBackground(host, view));
	};
	const changed = () => {
		update();
		// The page can fade its background, which then has its final color later than the text.
		const fades = pageElements(host).flatMap((element) =>
			element.getAnimations().filter((animation) => animation instanceof CSSTransition),
		);
		if (fades.length) {
			void Promise.allSettled(fades.map((fade) => fade.finished)).then(update);
		}
	};
	// No event announces a theme change. A transition on the inherited text color reports one while the
	// notebook shows, and an animation restarts whenever it returns, such as in a tab or a scrolled output.
	const probe = document.createElement("div");
	probe.className = "pyobservablejs-probe";
	host.append(probe);
	probe.addEventListener("transitionstart", changed);
	probe.addEventListener("animationstart", changed);
	signal.addEventListener("abort", () => probe.remove(), { once: true });
	return (theme) => {
		current = theme;
		update();
	};
}

function pageBackground(host: Element, view: Window): string | null {
	return (
		pageElements(host)
			.map((element) => view.getComputedStyle(element).backgroundColor)
			.find((color) => color && channels(color, host.ownerDocument)[3] > 0) ?? null
	);
}

/** An element and its ancestors, across the shadow roots between them. */
function pageElements(element: Element): Array<Element> {
	const elements: Array<Element> = [];
	for (let current: Element | null = element; current;) {
		elements.push(current);
		const root = current.getRootNode();
		current = current.parentElement ?? (root instanceof ShadowRoot ? root.host : null);
	}
	return elements;
}

function textScheme(color: string, document: Document): "light" | "dark" {
	const [red, green, blue] = channels(color, document);
	return 0.299 * red + 0.587 * green + 0.114 * blue > 128 ? "dark" : "light";
}

/** Red, green, and blue up to 255, and opacity up to 1 or 255. */
function channels(color: string, document: Document): [number, number, number, number] {
	const rgb = /^rgba?\((.+)\)$/.exec(color)?.[1];
	if (rgb !== undefined) {
		const [red = 0, green = 0, blue = 0, alpha = 1] = rgb.split(/[\s,/]+/).map(Number);
		return [red, green, blue, alpha];
	}
	// Computed colors keep syntaxes such as oklch(), which a canvas converts.
	const context = Object.assign(document.createElement("canvas"), { width: 1, height: 1 }).getContext("2d");
	if (!color || color === "transparent" || !context) {
		return [0, 0, 0, 0];
	}
	context.fillStyle = color;
	context.fillRect(0, 0, 1, 1);
	const [red = 0, green = 0, blue = 0, alpha = 0] = context.getImageData(0, 0, 1, 1).data;
	return [red, green, blue, alpha];
}

function installStyle(root: HTMLElement, name: string, css: () => string): void {
	const tree = root.getRootNode();
	const target = tree instanceof ShadowRoot ? tree : root.ownerDocument.head;
	const styles = Array.from(target.children).filter((child) => child instanceof HTMLStyleElement);
	if (styles.some((style) => style.dataset.pyobservablejs === name)) {
		return;
	}
	const style = root.ownerDocument.createElement("style");
	style.dataset.pyobservablejs = name;
	style.textContent = css();
	// Styles that cells add must come later in the shadow root to win ties.
	if (tree instanceof ShadowRoot) {
		tree.prepend(style);
	} else {
		target.append(style);
	}
}

/**
 * Element rules keep the weight of a bare element, so a cell's own stylesheet
 * overrides them. Inputs gives its rules no weight and needs the root's class.
 */
function notebookStyles(): string {
	return [
		baseCss,
		`:where(.pyobservablejs-notebook) { ${globalCss} }`,
		`.pyobservablejs-notebook { ${inputsCss} ${inspectorCss} ${highlightCss} ${plotCss} }`,
		inputsThemeCss,
		notebookCss,
	].join("\n");
}

function themeName(theme: Theme | null): string {
	if (theme === null) {
		return "host";
	}
	return isPair(theme) ? `light-dark(${theme.light}, ${theme.dark})` : theme;
}

function themeRule(name: string, theme: Theme | null): string {
	const selector = `.pyobservablejs-notebook[data-theme="${name}"]`;
	if (theme === null) {
		return `${pairRule(selector, HOST_THEME)}\n${hostCss.replace(":root", selector)}`;
	}
	return isPair(theme) ? pairRule(selector, theme) : THEME_CSS[theme].replaceAll(":root", selector);
}

function isPair(theme: Theme): theme is ThemePair {
	return !isString(theme);
}

/** Both themes in one rule, so the color scheme that the notebook inherits selects between them. */
function pairRule(selector: string, theme: ThemePair): string {
	const light = themeColors(theme.light);
	const dark = themeColors(theme.dark);
	const colors = Array.from(
		new Set([...light.keys(), ...dark.keys()]),
		(color) => `${color}: light-dark(${light.get(color) ?? "initial"}, ${dark.get(color) ?? "initial"});`,
	);
	return `${selector} { ${colors.join(" ")} }`;
}

function themeColors(theme: NotebookTheme): Map<string, string> {
	return new Map(
		Array.from(THEME_CSS[theme].matchAll(/(--[\w-]+)\s*:\s*([^;}]+)/g), ([, name = "", value = ""]) => [
			name,
			value.trim(),
		]),
	);
}
