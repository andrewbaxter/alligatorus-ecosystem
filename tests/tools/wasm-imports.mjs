// Checks a browser app's wasm module imports from the host alone: every import's module is one of the named ones
// (the browser's `webidl`, an embedder's host module), none a C runtime's (WASI's `wasi_snapshot_preview1`, `env`).
// Prints the import count, or each import of another module.
// Usage: node tests/tools/wasm-imports.mjs <main.wasm> <module>...
import { readFileSync } from "node:fs";
const allowed = new Set(process.argv.slice(3));
const imports = WebAssembly.Module.imports(new WebAssembly.Module(readFileSync(process.argv[2])));
const other = imports.filter((i) => !allowed.has(i.module));
for (const i of other) console.log("import " + i.module + "." + i.name + " (" + i.kind + ")");
if (other.length > 0) process.exit(1);
console.log("imports: " + imports.length + ", all of " + [...allowed].join(", "));
