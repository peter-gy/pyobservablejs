export type AttachmentInfo = {
	url: string;
	mimeType?: string;
	lastModified?: number;
	size?: number;
};

/**
 * The identity of an attachment: its POSIX path relative to the notebook, so
 * `./data/../rows.csv` and `rows.csv` name one file. URLs identify themselves.
 */
export function attachmentName(name: string): string {
	if (/^[a-z][a-z\d+.-]+:/i.test(name)) {
		return name;
	}
	const root = name.startsWith("/") ? "/" : "";
	const parts: Array<string> = [];
	for (const part of name.split("/")) {
		if (part === "" || part === ".") {
			continue;
		}
		if (part !== "..") {
			parts.push(part);
		} else if (parts.length > 0 && parts.at(-1) !== "..") {
			parts.pop();
		} else if (!root) {
			parts.push(part);
		}
	}
	return root + parts.join("/");
}
