import { rgb } from "d3-color";

/** An axis-aligned rectangle in canvas pixels, with fractional edges. */
export interface Rectangle {
	x: number;
	y: number;
	width: number;
	height: number;
}

/**
 * RGBA pixels of a canvas whose content is known exactly. Rectangles and image
 * data are. A canvas that takes any other drawing gives up its pixels.
 */
export class Pixels {
	readonly width: number;
	readonly height: number;
	/** Bytes in RGBA order without premultiplied alpha. */
	readonly data: Uint8ClampedArray<ArrayBuffer>;

	constructor(width: number, height: number) {
		this.width = width;
		this.height = height;
		this.data = new Uint8ClampedArray(width * height * 4);
	}

	/** Blend a CSS color over a rectangle. Returns false for a color without a constant value. */
	paint(rectangle: Rectangle, color: string, opacity: number): boolean {
		const { r, g, b, opacity: alpha } = rgb(color);
		if (Number.isNaN(alpha) || (alpha > 0 && Number.isNaN(r))) {
			return false;
		}
		const { data } = this;
		this.#cover(rectangle, (offset, coverage) => {
			const source = alpha * opacity * coverage;
			const target = (data[offset + 3] / 255) * (1 - source);
			const result = source + target;
			if (result > 0) {
				data[offset] = (r * source + data[offset] * target) / result;
				data[offset + 1] = (g * source + data[offset + 1] * target) / result;
				data[offset + 2] = (b * source + data[offset + 2] * target) / result;
				data[offset + 3] = result * 255;
			}
		});
		return true;
	}

	clear(rectangle: Rectangle): void {
		this.#cover(rectangle, (offset, coverage) => {
			this.data[offset + 3] *= 1 - coverage;
			if (coverage === 1) {
				this.data.fill(0, offset, offset + 4);
			}
		});
	}

	write(image: ImageData, x: number, y: number): void {
		for (let row = Math.max(0, -y); row < Math.min(image.height, this.height - y); row++) {
			const from = Math.max(0, -x);
			const to = Math.min(image.width, this.width - x);
			if (from < to) {
				const start = row * image.width;
				const source = image.data.subarray((start + from) * 4, (start + to) * 4);
				this.data.set(source, ((y + row) * this.width + x + from) * 4);
			}
		}
	}

	read(x: number, y: number, width: number, height: number): ImageData {
		const image = new ImageData(width, height);
		const target = new Pixels(width, height);
		target.write(new ImageData(this.data, this.width, this.height), -x, -y);
		image.data.set(target.data);
		return image;
	}

	/** Visit the pixels that a rectangle touches, with the share of each that it covers. */
	#cover({ x, y, width, height }: Rectangle, visit: (offset: number, coverage: number) => void): void {
		const [left, right] = [Math.min(x, x + width), Math.max(x, x + width)];
		const [top, bottom] = [Math.min(y, y + height), Math.max(y, y + height)];
		for (let row = Math.max(0, Math.floor(top)); row < Math.min(this.height, Math.ceil(bottom)); row++) {
			const rows = Math.min(bottom, row + 1) - Math.max(top, row);
			for (let column = Math.max(0, Math.floor(left)); column < Math.min(this.width, Math.ceil(right)); column++) {
				const columns = Math.min(right, column + 1) - Math.max(left, column);
				visit((row * this.width + column) * 4, rows * columns);
			}
		}
	}

	/** Encode as PNG. The data stays uncompressed, since `toDataURL` cannot wait for a compressor. */
	toPng(): Uint8Array<ArrayBuffer> {
		const stride = this.width * 4;
		const raw = new Uint8Array((stride + 1) * this.height);
		for (let row = 0; row < this.height; row++) {
			raw.set(this.data.subarray(row * stride, (row + 1) * stride), row * (stride + 1) + 1);
		}
		const header = new DataView(new ArrayBuffer(13));
		header.setUint32(0, this.width);
		header.setUint32(4, this.height);
		header.setUint8(8, 8);
		header.setUint8(9, 6);
		return concat([
			new Uint8Array([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]),
			chunk("IHDR", new Uint8Array(header.buffer)),
			chunk("IDAT", storedZlib(raw)),
			chunk("IEND", new Uint8Array()),
		]);
	}
}

const STORED_BLOCK = 0xff_ff;

/** Wrap bytes in a zlib stream of stored blocks. */
function storedZlib(bytes: Uint8Array): Uint8Array {
	const parts: Array<Uint8Array> = [new Uint8Array([0x78, 0x01])];
	for (let start = 0; start === 0 || start < bytes.length; start += STORED_BLOCK) {
		const block = bytes.subarray(start, start + STORED_BLOCK);
		const header = new DataView(new ArrayBuffer(5));
		header.setUint8(0, start + STORED_BLOCK >= bytes.length ? 1 : 0);
		header.setUint16(1, block.length, true);
		header.setUint16(3, STORED_BLOCK - block.length, true);
		parts.push(new Uint8Array(header.buffer), block);
	}
	let low = 1;
	let high = 0;
	for (const byte of bytes) {
		low = (low + byte) % 65_521;
		high = (high + low) % 65_521;
	}
	parts.push(uint32(high * 0x1_00_00 + low));
	return concat(parts);
}

function chunk(type: string, data: Uint8Array): Uint8Array {
	const body = concat([new TextEncoder().encode(type), data]);
	return concat([uint32(data.length), body, uint32(crc32(body))]);
}

const CRC_TABLE = Uint32Array.from({ length: 256 }, (_, index) => {
	let value = index;
	for (let bit = 0; bit < 8; bit++) {
		value = value & 1 ? 0xed_b8_83_20 ^ (value >>> 1) : value >>> 1;
	}
	return value;
});

function crc32(bytes: Uint8Array): number {
	let value = 0xff_ff_ff_ff;
	for (const byte of bytes) {
		value = CRC_TABLE[(value ^ byte) & 0xff] ^ (value >>> 8);
	}
	return (value ^ 0xff_ff_ff_ff) >>> 0;
}

function uint32(value: number): Uint8Array {
	const view = new DataView(new ArrayBuffer(4));
	view.setUint32(0, value);
	return new Uint8Array(view.buffer);
}

function concat(parts: ReadonlyArray<Uint8Array>): Uint8Array<ArrayBuffer> {
	const result = new Uint8Array(parts.reduce((length, part) => length + part.length, 0));
	let offset = 0;
	for (const part of parts) {
		result.set(part, offset);
		offset += part.length;
	}
	return result;
}
