import { Buffer } from "node:buffer";
import { expect, test } from "vite-plus/test";
import { Pixels } from "../src/pixels";

test("blends partial coverage and opacity like a canvas", () => {
	const pixels = new Pixels(3, 1);
	expect(pixels.paint({ x: 0, y: 0, width: 3, height: 1 }, "white", 1)).toBe(true);
	pixels.paint({ x: 0.5, y: 0, width: 1.5, height: 1 }, "#000", 1);
	expect(Array.from(pixels.data)).toEqual([128, 128, 128, 255, 0, 0, 0, 255, 255, 255, 255, 255]);
	pixels.clear({ x: 1, y: 0, width: 1, height: 1 });
	expect(Array.from(pixels.data.subarray(4, 8))).toEqual([0, 0, 0, 0]);
});

test("refuses colors without a constant value", () => {
	expect(new Pixels(1, 1).paint({ x: 0, y: 0, width: 1, height: 1 }, "var(--accent)", 1)).toBe(false);
});

test("encodes PNG files that decoders read back", async () => {
	const pixels = new Pixels(300, 80);
	pixels.paint({ x: 10, y: 20, width: 5, height: 5 }, "rgb(1, 2, 3)", 1);
	const png = Buffer.from(pixels.toPng());
	expect(png.subarray(1, 4).toString()).toBe("PNG");
	expect([png.readUInt32BE(16), png.readUInt32BE(20)]).toEqual([300, 80]);
	const length = png.readUInt32BE(33);
	const inflated = new Blob([png.subarray(41, 41 + length)]).stream().pipeThrough(new DecompressionStream("deflate"));
	const rows = new Uint8Array(await new Response(inflated).arrayBuffer());
	const offset = 22 * (300 * 4 + 1) + 1 + 12 * 4;
	expect(Array.from(rows.subarray(offset, offset + 4))).toEqual([1, 2, 3, 255]);
});
