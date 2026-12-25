import { isObjectValue } from "./value-kind";

/** Freeze a tree of plain records and arrays that callers share. */
export function freeze<Value>(value: Value): Value {
	if (isObjectValue(value) && !Object.isFrozen(value)) {
		Object.freeze(value);
		Object.values(value).forEach(freeze);
	}
	return value;
}
