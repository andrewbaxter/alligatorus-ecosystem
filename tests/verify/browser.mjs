// Runs a page in headless chromium over the DevTools protocol: serves DIR over http, opens PAGE (default
// index.html), waits WAIT_MS, then prints the console messages and uncaught exceptions, and the JSON value of
// EXPR evaluated in the page (awaited when it is a promise).
// Usage: node browser.mjs DIR [--page PAGE] [--wait WAIT_MS] [--expr EXPR] [--events FILE] [--shot PNG]
//   --url URL: open URL (a server already running) instead of DIR's PAGE.
//   --events FILE: a JSON list of steps run after the wait, each {"pointer": {type, x, y, pressure, tiltX, tiltY,
//   pointerType}} (dispatched as Input.dispatchMouseEvent/dispatchTouchEvent is not used: pointer events are
//   synthesized in the page so pressure and tilt carry through), {"wait": ms} or {"eval": expr}.
//   --shot PNG: a screenshot of the page at the end.
// Chromium is $CHROMIUM (default: chromium on PATH).
import { spawn } from "node:child_process";
import { createServer } from "node:http";
import { readFile, mkdtemp, rm } from "node:fs/promises";
import { join, extname, resolve } from "node:path";
import { tmpdir } from "node:os";

const args = process.argv.slice(2);
const dir = resolve(args[0]);
const opt = (name, dflt) => {
    const i = args.indexOf(name);
    return i < 0 ? dflt : args[i + 1];
};
const page = opt("--page", "index.html");
const waitMs = Number(opt("--wait", "1500"));
const expr = opt("--expr", null);
const eventsFile = opt("--events", null);
const shot = opt("--shot", null);
const url = opt("--url", null);

const types = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".wasm": "application/wasm",
    ".json": "application/json",
    ".map": "application/json",
};
const server = createServer(async (req, res) => {
    const path = join(dir, decodeURIComponent(new URL(req.url, "http://x").pathname));
    try {
        const body = await readFile(path);
        res.writeHead(200, { "content-type": types[extname(path)] || "application/octet-stream" });
        res.end(body);
    } catch {
        res.writeHead(404);
        res.end();
    }
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const port = server.address().port;

const profile = await mkdtemp(join(process.env.TMPDIR || tmpdir(), "chromium-"));
const chrome = spawn(
    process.env.CHROMIUM || "chromium",
    [
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu-sandbox",
        "--use-angle=swiftshader",
        "--enable-unsafe-swiftshader",
        "--remote-debugging-port=0",
        `--user-data-dir=${profile}`,
        "about:blank",
    ],
    { stdio: ["ignore", "ignore", "pipe"] },
);
const wsUrl = await new Promise((ok, fail) => {
    let buf = "";
    chrome.stderr.on("data", (d) => {
        buf += d;
        const m = buf.match(/DevTools listening on (ws:\/\/\S+)/);
        if (m) ok(m[1]);
    });
    chrome.on("exit", () => fail(new Error("chromium exited: " + buf)));
    chrome.on("error", fail);
});

const browserWs = new WebSocket(wsUrl);
await new Promise((ok) => browserWs.addEventListener("open", ok));
let nextId = 1;
const pending = new Map();
const listeners = [];
browserWs.addEventListener("message", (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pending.has(msg.id)) {
        const { ok, fail } = pending.get(msg.id);
        pending.delete(msg.id);
        if (msg.error) fail(new Error(JSON.stringify(msg.error)));
        else ok(msg.result);
    } else {
        for (const l of listeners) l(msg);
    }
});
const send = (method, params = {}, sessionId) =>
    new Promise((ok, fail) => {
        const id = nextId++;
        pending.set(id, { ok, fail });
        browserWs.send(JSON.stringify({ id, method, params, sessionId }));
    });

const { targetId } = await send("Target.createTarget", { url: "about:blank" });
const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
const out = [];
listeners.push((msg) => {
    if (msg.sessionId !== sessionId) return;
    if (msg.method === "Runtime.consoleAPICalled") {
        out.push(
            "console." +
                msg.params.type +
                ": " +
                msg.params.args.map((a) => (a.value !== undefined ? a.value : a.description)).join(" "),
        );
    } else if (msg.method === "Runtime.exceptionThrown") {
        const d = msg.params.exceptionDetails;
        out.push("exception: " + (d.exception ? d.exception.description : d.text));
    }
});
await send("Runtime.enable", {}, sessionId);
await send("Page.enable", {}, sessionId);
await send("Page.navigate", { url: url || `http://127.0.0.1:${port}/${page}` }, sessionId);
await new Promise((ok) => setTimeout(ok, waitMs));

const evaluate = async (e) => {
    const r = await send("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true }, sessionId);
    if (r.exceptionDetails) {
        return { exception: r.exceptionDetails.exception ? r.exceptionDetails.exception.description : r.exceptionDetails.text };
    }
    return r.result.value;
};
if (eventsFile) {
    const steps = JSON.parse(await readFile(eventsFile, "utf8"));
    for (const step of steps) {
        if (step.wait !== undefined) await new Promise((ok) => setTimeout(ok, step.wait));
        if (step.eval !== undefined) out.push("eval: " + JSON.stringify(await evaluate(step.eval)));
        if (step.pointer !== undefined) {
            const p = step.pointer;
            await evaluate(
                `(() => { const p = ${JSON.stringify(p)}; const t = document.querySelector(p.target || "canvas");` +
                    ` const r = t.getBoundingClientRect();` +
                    ` t.dispatchEvent(new PointerEvent(p.type, {bubbles: true, cancelable: true, pointerId: 1,` +
                    ` pointerType: p.pointerType || "pen", isPrimary: true, clientX: r.left + p.x, clientY: r.top + p.y,` +
                    ` pressure: p.pressure ?? 0.5, tiltX: p.tiltX ?? 0, tiltY: p.tiltY ?? 0, twist: p.twist ?? 0,` +
                    ` button: p.button ?? 0, buttons: p.type === "pointerup" ? 0 : 1})); })()`,
            );
        }
    }
}
if (expr) out.push("result: " + JSON.stringify(await evaluate(expr)));
if (shot) {
    const { data } = await send("Page.captureScreenshot", { format: "png" }, sessionId);
    const { writeFile } = await import("node:fs/promises");
    await writeFile(shot, Buffer.from(data, "base64"));
}
for (const line of out) console.log(line);
const exited = new Promise((ok) => chrome.on("exit", ok));
chrome.kill();
await exited;
server.close();
// chromium's helpers may still be writing into the profile as it goes; a second pass catches what they left.
await rm(profile, { recursive: true, force: true }).catch(() => rm(profile, { recursive: true, force: true }));
process.exit(0);
