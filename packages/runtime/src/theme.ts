import type { NotebookTheme } from "@observablehq/notebook-kit";
import { isString } from "./value-kind";

/** One theme, or a pair that the color scheme around the notebook selects from. */
export type Theme = NotebookTheme | ThemePair;
export type ThemePair = Readonly<{ light: NotebookTheme; dark: NotebookTheme }>;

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

/** The value of Notebook Kit's `theme` attribute. */
export function themeAttribute(theme: Theme): string {
	return isString(theme) ? theme : `light-dark(${theme.light}, ${theme.dark})`;
}
