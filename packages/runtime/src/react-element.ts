import { isCallable, isObjectValue, isString } from "./value-kind";

// React tags elements with this registered symbol, so detection needs no React import.
const REACT_ELEMENT = Symbol.for("react.transitional.element");

type ReactElement = { $$typeof: symbol; type: unknown };

export function isReactElement<Value>(value: Value): value is Value & ReactElement {
	return isObjectValue(value) && "$$typeof" in value && value.$$typeof === REACT_ELEMENT;
}

/** The tag of an intrinsic element, or the name of its component. */
export function reactElementName({ type }: ReactElement): string {
	if (isString(type)) {
		return type;
	}
	if (!isCallable(type)) {
		return "Component";
	}
	const name = "displayName" in type ? type.displayName : type.name;
	return isString(name) && name ? name : "Component";
}
