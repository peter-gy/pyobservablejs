/** Width of the page that the embedded engine evaluates in, in CSS pixels. */
const PAGE_WIDTH = 640;

/**
 * The engine has no layout. Every observed element counts as visible, so cells
 * that wait for their visibility evaluate.
 */
export class VisibleIntersectionObserver implements IntersectionObserver {
	readonly root = null;
	readonly rootMargin = "0px";
	readonly scrollMargin = "0px";
	readonly thresholds = [0];
	readonly #observed = new Set<Element>();
	readonly #callback: IntersectionObserverCallback;

	constructor(callback: IntersectionObserverCallback) {
		this.#callback = callback;
	}

	observe(target: Element): void {
		this.#observed.add(target);
		queueMicrotask(() => {
			if (!this.#observed.has(target)) {
				return;
			}
			const rect = target.getBoundingClientRect();
			this.#callback(
				[
					{
						target,
						isIntersecting: true,
						intersectionRatio: 1,
						intersectionRect: rect,
						boundingClientRect: rect,
						rootBounds: null,
						time: performance.now(),
					},
				],
				this,
			);
		});
	}

	unobserve(target: Element): void {
		this.#observed.delete(target);
	}

	disconnect(): void {
		this.#observed.clear();
	}

	takeRecords(): Array<IntersectionObserverEntry> {
		return [];
	}
}

/** Reports the page width once for each observed element, since nothing resizes. */
export class PageResizeObserver implements ResizeObserver {
	readonly #observed = new Set<Element>();
	readonly #callback: ResizeObserverCallback;

	constructor(callback: ResizeObserverCallback) {
		this.#callback = callback;
	}

	observe(target: Element): void {
		this.#observed.add(target);
		queueMicrotask(() => {
			if (!this.#observed.has(target)) {
				return;
			}
			const size = [{ inlineSize: PAGE_WIDTH, blockSize: 0 }];
			this.#callback(
				[
					{
						target,
						contentRect: new DOMRectReadOnly(0, 0, PAGE_WIDTH, 0),
						borderBoxSize: size,
						contentBoxSize: size,
						devicePixelContentBoxSize: size,
					},
				],
				this,
			);
		});
	}

	unobserve(target: Element): void {
		this.#observed.delete(target);
	}

	disconnect(): void {
		this.#observed.clear();
	}
}
