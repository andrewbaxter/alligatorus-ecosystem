// Checks an app dir's source map against its frame sidecar: every mapped position names an in-range frame at column
// 0 of the one source (the sidecar's file name), and every frame's parent is an earlier frame. Prints the counts;
// with -v, each mapped line of a js map.
// Usage: node tests/tools/map_check.mjs <dir> [--text NAME | --wasm] [-v] [--parents]
//   default: main.js + main.js.map (sidecar named by the map); --text NAME: NAME + NAME.map (a stylesheet's map);
//   --wasm: main.wasm.map (binaryen's; one segment per instruction, generated lines/columns are wasm binary
//   offsets); --parents: fail unless some frame has a parent
import { readFileSync } from "node:fs";
const dir = process.argv[2];
const flags = process.argv.slice(3);
const wasm = flags.includes("--wasm");
const ti = flags.indexOf("--text");
const text = ti < 0 ? "main.js" : flags[ti + 1];
const js = wasm ? [] : readFileSync(dir + "/" + text, "utf8").split("\n");
const map = JSON.parse(readFileSync(dir + (wasm ? "/main.wasm.map" : "/" + text + ".map"), "utf8"));
if (map.version !== 3 || map.sources.length !== 1) throw new Error("map header");
const frames = JSON.parse(readFileSync(dir + "/" + map.sources[0], "utf8"));
const A = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
function vlq(s) {
  const out = [];
  let v = 0, sh = 0;
  for (const c of s) {
    const d = A.indexOf(c);
    if (d < 0) throw new Error("bad vlq char " + c);
    v |= (d & 31) << sh;
    if (d & 32) sh += 5;
    else { out.push(v & 1 ? -(v >>> 1) : v >>> 1); v = 0; sh = 0; }
  }
  return out;
}
let src = 0, line = 0, col = 0, mapped = 0, parents = 0;
map.mappings.split(";").forEach((group, i) => {
  let gcol = 0;
  for (const seg of group.split(",")) {
    if (!seg) continue;
    const f = vlq(seg);
    gcol += f[0];
    if (f.length === 1) continue; // a generated position with no source (binaryen ends a range this way)
    if (f.length !== 4) throw new Error("segment with " + f.length + " fields at line " + (i + 1));
    src += f[1]; line += f[2]; col += f[3];
    if (src !== 0 || col !== 0 || (!wasm && gcol !== 0)) throw new Error("segment off source 0 column 0 at line " + (i + 1));
    const fr = frames.frames[line];
    if (!fr) throw new Error("frame " + line + " out of range at line " + (i + 1));
    mapped++;
    if (flags.includes("-v") && !wasm) console.log(String(i + 1).padStart(3), "frame", line, JSON.stringify(fr), "|", js[i]);
  }
});
frames.frames.forEach((fr, i) => {
  if (fr.parent === null) return;
  if (!(fr.parent < i)) throw new Error("frame " + i + " has a later parent " + fr.parent);
  parents++;
});
console.log("lines", js.length, "mapped", mapped, "frames", frames.frames.length, "with parent", parents, "sources", JSON.stringify(frames.sources));
if (flags.includes("--parents") && parents === 0) { console.log("FAIL: no frame has a parent"); process.exit(1); }
