// Runs a platform_browser.atz app dir's main.js under a stub DOM: prints the first element appended to the body as
// `<tag>:<textContent>`, the number of handles the app released and its live heap blocks after the run (the test
// platform layer's `heap_live()`).
// Usage: node tests/tools/web_stub.mjs <dir>
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";

const dir = process.argv[2];
function element(tag) {
  return { tag, children: [], textContent: null, appendChild(c) { this.children.push(c); return c; } };
}
const body = element("body");
const document = { body, createElement(tag) { return element(tag); } };
let released = 0;
let instance = null;
const wasmBytes = fs.readFileSync(path.join(dir, "main.wasm"));
const stubWebAssembly = {
  instantiateStreaming: async (response, imports) => {
    const release = imports.webidl.release;
    imports.webidl.release = (h) => { released++; return release(h); };
    const r = await WebAssembly.instantiate(wasmBytes, imports);
    instance = r.instance;
    return r;
  },
};
const ctx = { document, fetch: async () => ({}), WebAssembly: stubWebAssembly, TextDecoder, TextEncoder, Uint8Array, Uint32Array, Array, Number, BigInt, console };
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(dir, "main.js"), "utf8"), ctx);
await new Promise((resolve) => setTimeout(resolve, 200));
const first = body.children[0];
console.log(
  (first ? first.tag + ":" + first.textContent : "none") + " released:" + released + " heap:" + instance.exports.heap_live(),
);
