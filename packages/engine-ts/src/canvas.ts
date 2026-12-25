import { Buffer } from "buffer/index.js";
import { Pixels } from "./pixels";
import type { Rectangle } from "./pixels";
import type { ICanvasAdapter, ICanvasAdapterCaller, ICanvasRenderingContext2D } from "happy-dom";

type Canvas = ICanvasAdapterCaller["canvas"];

const NO_PIXELS =
	"The embedded engine draws only rectangles. Evaluate this notebook in a browser or headless Chromium to read this canvas.";

const PAINT = ["drawImage", "fill", "fillText", "stroke", "strokeRect", "strokeText"];

const INITIAL_STATE = {
	direction: "ltr",
	fillStyle: "#000000",
	filter: "none",
	font: "10px sans-serif",
	fontKerning: "auto",
	globalAlpha: 1,
	globalCompositeOperation: "source-over",
	imageSmoothingEnabled: true,
	imageSmoothingQuality: "low",
	letterSpacing: "0px",
	lineCap: "butt",
	lineDashOffset: 0,
	lineJoin: "miter",
	lineWidth: 1,
	miterLimit: 10,
	shadowBlur: 0,
	shadowColor: "rgba(0, 0, 0, 0)",
	shadowOffsetX: 0,
	shadowOffsetY: 0,
	strokeStyle: "#000000",
	textAlign: "start",
	textBaseline: "alphabetic",
	wordSpacing: "0px",
};

const PATH = [
	"arc",
	"arcTo",
	"bezierCurveTo",
	"closePath",
	"ellipse",
	"lineTo",
	"moveTo",
	"quadraticCurveTo",
	"rect",
	"roundRect",
];

const drawNothing = (names: ReadonlyArray<string>) => Object.fromEntries(names.map((name) => [name, () => {}]));

/** `Path2D` for a context that draws no paths. */
export class DrawnPath {
	addPath(): void {}
}
Object.assign(DrawnPath.prototype, drawNothing(PATH));

type DrawingState = typeof INITIAL_STATE;

const createGradient = () => ({ addColorStop() {} });

/** Paints one recorded drawing. Returns false when this engine cannot rasterize it. */
type Drawing = (pixels: Pixels) => boolean;

const MAX_PENDING = 4096;

/**
 * The pixels of one canvas. Drawings are recorded and painted when something
 * reads the pixels, since most canvases are only drawn to.
 */
class Surface {
	readonly #canvas: Canvas;
	#pixels: Pixels;
	/** Drawings since the last paint, or `null` after one that cannot be rasterized. */
	#pending: Array<Drawing> | null = [];

	constructor(canvas: Canvas) {
		this.#canvas = canvas;
		this.#pixels = new Pixels(0, 0);
	}

	draw(drawing: Drawing): void {
		this.#pending?.push(drawing);
		if (this.#pending && this.#pending.length > MAX_PENDING) {
			this.#paint();
		}
	}

	giveUp(): void {
		this.#pending = null;
	}

	reset(): void {
		this.#pixels = new Pixels(0, 0);
		this.#pending = [];
	}

	#paint(): void {
		const { width, height } = this.#canvas;
		if (this.#pixels.width !== width || this.#pixels.height !== height) {
			// A new size clears the canvas.
			this.#pixels = new Pixels(width, height);
		}
		this.#pending = this.#pending?.every((drawing) => drawing(this.#pixels)) ? [] : null;
	}

	get pixels(): Pixels {
		this.#paint();
		if (this.#pending === null) {
			throw new Error(NO_PIXELS);
		}
		return this.#pixels;
	}
}

const surfaces = new WeakMap<object, Surface>();
const contexts = new WeakMap<object, ICanvasRenderingContext2D & { reset(): void }>();

function surfaceOf(canvas: Canvas): Surface {
	const surface = surfaces.get(canvas) ?? new Surface(canvas);
	surfaces.set(canvas, surface);
	return surface;
}

/**
 * Canvas support for an engine without a rasterizer. Drawing keeps its state,
 * text has an estimated width, and rectangles have exact pixels. Reading any
 * other drawing fails instead of returning wrong pixels. WebGL is unavailable, as
 * on a device without a GPU.
 */
export const canvasAdapter: ICanvasAdapter = {
	getContext({ canvas }, type) {
		if (type !== "2d") {
			return null;
		}
		const context = contexts.get(canvas) ?? createContext(canvas);
		contexts.set(canvas, context);
		return context;
	},
	toDataURL({ canvas }) {
		const png = surfaceOf(canvas).pixels.toPng();
		return `data:image/png;base64,${Buffer.from(png).toString("base64")}`;
	},
	toBlob({ canvas, window }, callback) {
		const blob = new window.Blob([surfaceOf(canvas).pixels.toPng()], { type: "image/png" });
		setTimeout(callback, 0, blob);
	},
};

function createContext(canvas: Canvas): ICanvasRenderingContext2D & { reset(): void } {
	const surface = surfaceOf(canvas);
	const giveUp = () => surface.giveUp();
	let transform = new DOMMatrix();
	let dash: Array<number> = [];
	let clipped = false;
	/** The canvas pixels of a rectangle, unless a clip, a rotation, or an effect changes its shape. */
	const place = (x: number, y: number, width: number, height: number): Rectangle | null => {
		const { a, b, c, d, e, f } = transform;
		const plain = context.shadowColor === INITIAL_STATE.shadowColor && context.filter === INITIAL_STATE.filter;
		return b === 0 && c === 0 && plain && !clipped
			? { x: a * x + e, y: d * y + f, width: a * width, height: d * height }
			: null;
	};
	const saved: Array<{ state: DrawingState; transform: DOMMatrix; dash: Array<number>; clipped: boolean }> = [];
	const context = {
		...drawNothing([...PATH, "beginPath", "drawFocusIfNeeded"]),
		...Object.fromEntries(PAINT.map((name) => [name, giveUp])),
		...INITIAL_STATE,
		canvas,
		fillRect(...rectangle: [number, number, number, number]) {
			const placed = place(...rectangle);
			const { fillStyle, globalAlpha, globalCompositeOperation: operation } = context;
			if (placed === null || operation !== "source-over" || typeof fillStyle !== "string") {
				giveUp();
			} else {
				surface.draw((pixels) => pixels.paint(placed, fillStyle, globalAlpha));
			}
		},
		clearRect(...rectangle: [number, number, number, number]) {
			const placed = place(...rectangle);
			if (placed === null) {
				giveUp();
			} else if (covers(placed, canvas)) {
				surface.reset();
			} else {
				surface.draw((pixels) => {
					pixels.clear(placed);
					return true;
				});
			}
		},
		putImageData(image: ImageData, x: number, y: number, ...dirty: Array<number>) {
			if (dirty.length) {
				giveUp();
				return;
			}
			const copy = new ImageData(image.data.slice(), image.width, image.height);
			surface.draw((pixels) => {
				pixels.write(copy, Math.trunc(x), Math.trunc(y));
				return true;
			});
		},
		save() {
			saved.push({ state: drawingState(context), transform, dash, clipped });
		},
		restore() {
			const previous = saved.pop();
			if (previous) {
				({ transform, dash, clipped } = previous);
				Object.assign(context, previous.state);
			}
		},
		reset() {
			saved.length = 0;
			surface.reset();
			dash = [];
			clipped = false;
			transform = new DOMMatrix();
			Object.assign(context, INITIAL_STATE);
		},
		clip() {
			clipped = true;
		},
		rotate(angle: number) {
			transform = transform.rotate((angle * 180) / Math.PI);
		},
		scale(x: number, y: number) {
			transform = transform.scale(x, y);
		},
		translate(x: number, y: number) {
			transform = transform.translate(x, y);
		},
		transform(...matrix: Array<number>) {
			transform = transform.multiply(new DOMMatrix(matrix));
		},
		setTransform(first?: number | DOMMatrixInit, ...rest: Array<number>) {
			transform = typeof first === "number" ? new DOMMatrix([first, ...rest]) : DOMMatrix.fromMatrix(first);
		},
		resetTransform() {
			transform = new DOMMatrix();
		},
		getTransform: () => DOMMatrix.fromMatrix(transform),
		setLineDash(segments: Iterable<number>) {
			dash = Array.from(segments);
		},
		getLineDash: () => [...dash],
		isPointInPath: noPath,
		isPointInStroke: noPath,
		createLinearGradient: createGradient,
		createRadialGradient: createGradient,
		createConicGradient: createGradient,
		createPattern: () => ({ setTransform() {} }),
		createImageData: (width: number | ImageData, height: number) =>
			typeof width === "number" ? new ImageData(width, height) : new ImageData(width.width, width.height),
		getImageData: (x: number, y: number, width: number, height: number) =>
			surface.pixels.read(...integers(x, y, width, height)),
		measureText: (text: string) => measureText(String(text), context.font),
		getContextAttributes: () => ({ alpha: true, colorSpace: "srgb", desynchronized: false, willReadFrequently: false }),
	};
	return browserContext(context);
}

function browserContext(context: object): ICanvasRenderingContext2D & { reset(): void } {
	// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The members above are the browser contract.
	return context as ICanvasRenderingContext2D & { reset(): void };
}

function drawingState(context: DrawingState): DrawingState {
	// oxlint-disable-next-line typescript/no-unsafe-type-assertion -- The keys come from this very object.
	const names = Object.keys(INITIAL_STATE) as Array<keyof DrawingState>;
	return { ...INITIAL_STATE, ...Object.fromEntries(names.map((name) => [name, context[name]])) };
}

/** Clear a canvas and its drawing state, as browsers do when a script sets its size. */
export function resetCanvas(canvas: object): void {
	contexts.get(canvas)?.reset();
}

function noPath(): never {
	throw new Error(NO_PIXELS);
}

function integers(...values: [number, number, number, number]): [number, number, number, number] {
	const [x, y, width, height] = values.map(Math.trunc);
	return [x, y, width, height];
}

function covers({ x, y, width, height }: Rectangle, canvas: Canvas): boolean {
	return x <= 0 && y <= 0 && x + width >= canvas.width && y + height >= canvas.height;
}

/** Estimate text extents from the average advance widths of a sans-serif face. */
function measureText(text: string, font: string) {
	const [, value = "10", unit] = /([\d.]+)(px|pt|r?em)/.exec(font) ?? [];
	const size = Number(value) * (unit === "pt" ? 4 / 3 : unit?.endsWith("em") ? 16 : 1);
	const monospace = /mono|courier|consolas|menlo/i.test(font);
	let width = 0;
	for (const character of text) {
		width += monospace ? 0.6 : advance(character);
	}
	width *= size;
	const metrics = {
		width,
		actualBoundingBoxLeft: 0,
		actualBoundingBoxRight: width,
		actualBoundingBoxAscent: 0.72 * size,
		actualBoundingBoxDescent: 0.21 * size,
		fontBoundingBoxAscent: 0.9 * size,
		fontBoundingBoxDescent: 0.21 * size,
		emHeightAscent: 0.8 * size,
		emHeightDescent: 0.2 * size,
		alphabeticBaseline: 0,
		hangingBaseline: 0.72 * size,
		ideographicBaseline: -0.21 * size,
	};
	return { ...metrics, toJSON: () => metrics };
}

/** Advance width in ems. */
function advance(character: string): number {
	if (/\p{Mark}/u.test(character)) {
		return 0;
	}
	if (/[\u1100-\u{3fffd}]/u.test(character)) {
		return 1;
	}
	if (/[\s!'(),./:;I[\\\]fijlrt|]/.test(character)) {
		return 0.29;
	}
	if (/[%@MWmw]/.test(character)) {
		return 0.86;
	}
	return /[A-Z]/.test(character) ? 0.68 : 0.55;
}
