const join = (...parts: Array<string>) => parts.join("/").replaceAll(/\/+/g, "/");
export default { sep: "/", join, resolve: join };
