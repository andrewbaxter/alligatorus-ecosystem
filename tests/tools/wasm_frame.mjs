// Resolves the first wasm frame of a browser stack trace through an app dir's wasm source map: the frame
// `main.wasm:wasm-function[N]:0xOFFSET` names a byte offset in the module, the map's last segment at or before it
// names a frame of the sidecar (frames.json), whose chain is printed innermost first, one `source expr` per line
// (the root, last, is the outermost expansion site: an expression of the program).
// Usage: node tests/tools/wasm_frame.mjs <dir> <file holding the stack trace>
import { readFileSync } from "node:fs";
const dir = process.argv[2];
const stack = readFileSync(process.argv[3], "utf8");
const m = stack.match(/main\.wasm:wasm-function\[\d+\]:0x([0-9a-f]+)/);
if (!m) throw new Error("no wasm frame in the stack: " + stack);
const offset = parseInt(m[1], 16);
const map = JSON.parse(readFileSync(dir + "/main.wasm.map", "utf8"));
const frames = JSON.parse(readFileSync(dir + "/" + map.sources[0], "utf8"));
const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
function vlq(s) {
  const out = [];
  let v = 0, sh = 0;
  for (const c of s) {
    const d = A.indexOf(c);
    v |= (d & 31) << sh;
    if (d & 32) sh += 5;
    else { out.push(v & 1 ? -(v >>> 1) : v >>> 1); v = 0; sh = 0; }
  }
  return out;
}
// the module's offsets are the columns of the map's one generated line
let col = 0, line = 0, found = null;
for (const seg of map.mappings.split(";")[0].split(",")) {
  if (!seg) continue;
  const f = vlq(seg);
  col += f[0];
  if (col > offset) break;
  if (f.length === 1) { found = null; continue; }
  line += f[2];
  found = line;
}
if (found === null) throw new Error("offset 0x" + m[1] + " is in no mapped range");
for (let i = found; i !== null; i = frames.frames[i].parent) {
  const fr = frames.frames[i];
  console.log(fr.source, fr.expr);
}
