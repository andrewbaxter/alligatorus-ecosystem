// Checks a browser app's glue against its wasm module: the imports of the host module (the browser's `webidl`) each
// have exactly one glue function installed in main.js (a `Reflect.set(<imports>.<module>, "<name>", ...)` call per
// import, platform-browser.atz `_glue`, where `<imports>` is the js module's minted name of its `imports` variable),
// and every glue names an import of the module. Prints the counts, or the mismatch (an import with no glue or more
// than one, a glue naming no import).
// Usage: node tests/tools/wasm-glue.mjs <dir> <module>
import { readFileSync } from "node:fs";
import path from "node:path";
const dir = process.argv[2];
const mod = process.argv[3];
const imports = WebAssembly.Module.imports(new WebAssembly.Module(readFileSync(path.join(dir, "main.wasm"))))
  .filter((i) => i.module === mod)
  .map((i) => i.name);
const js = readFileSync(path.join(dir, "main.js"), "utf8");
const glue = new Map();
const re = new RegExp("Reflect\\.set\\([A-Za-z_$][\\w$]*\\." + mod + ", \"((?:[^\"\\\\]|\\\\.)*)\"", "g");
for (const m of js.matchAll(re)) {
  const name = JSON.parse('"' + m[1] + '"');
  glue.set(name, (glue.get(name) ?? 0) + 1);
}
let bad = 0;
for (const name of imports) {
  const n = glue.get(name) ?? 0;
  if (n !== 1) { console.log("import " + mod + "." + name + ": " + n + " glue functions"); bad++; }
}
for (const name of glue.keys()) {
  if (!imports.includes(name)) { console.log("glue " + mod + "." + name + ": no such import"); bad++; }
}
if (bad > 0) process.exit(1);
console.log("imports: " + imports.length + " of " + mod + ", one glue each");
