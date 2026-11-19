// Runs a page in headless chromium over the DevTools protocol: serves DIR over http, opens PAGE (default
// index.html), waits until UNTIL (an expression, awaited when it is a promise) is truthy, then prints the console
// messages and uncaught exceptions, and the JSON value of EXPR evaluated in the page (awaited when it is a promise).
// A condition still false after 60 s fails the run (exit 1). The page's wasm instances are `window.wasmInstances`.
// Usage: node browser.mjs DIR [--page PAGE] [--until UNTIL] [--expr EXPR] [--events FILE] [--shot PNG]
//   --url URL: open URL (a server already running) instead of DIR's PAGE.
//   --events FILE: a JSON list of steps run after the wait, each {"pointer": {type, x, y, pressure, tiltX, tiltY,
//   pointerType}} (dispatched as Input.dispatchMouseEvent/dispatchTouchEvent is not used: pointer events are
//   synthesized in the page so pressure and tilt carry through), {"mouse": {type, target, x, y, button}} (a real
//   mouse event through Input.dispatchMouseEvent: an active pointer, so the page may capture it; type mousePressed,
//   mouseMoved or mouseReleased, x and y relative to the target element), {"until": expr} (waits as UNTIL does) or
//   {"eval": expr}. Each pointer event's timeStamp is a virtual clock: the step's `t` (ms after the first pointer
//   event) or, without one, 16 ms after the previous pointer event, so what a page derives from event times does
//   not depend on how fast the steps run.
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
const until = opt("--until", null);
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
// every wasm instance the page makes, in order (`window.wasmInstances`): a check reads an app's exports from it (a
// test app's `heap_live()`, its live heap blocks)
await send(
    "Page.addScriptToEvaluateOnNewDocument",
    {
        source:
            "window.wasmInstances = [];" +
            " for (const f of ['instantiate', 'instantiateStreaming']) { const g = WebAssembly[f];" +
            " WebAssembly[f] = async (...a) => { const r = await g.apply(WebAssembly, a);" +
            " window.wasmInstances.push(r instanceof WebAssembly.Instance ? r : r.instance); return r; }; }",
    },
    sessionId,
);
await send("Page.navigate", { url: url || `http://127.0.0.1:${port}/${page}` }, sessionId);

const evaluate = async (e) => {
    const r = await send("Runtime.evaluate", { expression: e, awaitPromise: true, returnByValue: true }, sessionId);
    if (r.exceptionDetails) {
        return { exception: r.exceptionDetails.exception ? r.exceptionDetails.exception.description : r.exceptionDetails.text };
    }
    return r.result.value;
};
const finish = async (code) => {
    for (const line of out) console.log(line);
    const exited = new Promise((ok) => chrome.on("exit", ok));
    chrome.kill();
    await exited;
    server.close();
    // chromium's helpers may still be writing into the profile as it goes; a second pass catches what they left.
    await rm(profile, { recursive: true, force: true }).catch(() => rm(profile, { recursive: true, force: true }));
    process.exit(code);
};
const waitUntil = async (cond) => {
    const t0 = Date.now();
    while (true) {
        const v = await evaluate(cond);
        if (v && v.exception === undefined) return;
        if (Date.now() - t0 > 60000) {
            out.push("until timed out: " + cond + " (last " + JSON.stringify(v) + ")");
            await finish(1);
        }
        await new Promise((ok) => setTimeout(ok, 25));
    }
};
// load: the navigation's document, not about:blank
await waitUntil("location.href !== 'about:blank' && document.readyState === 'complete'");
if (until) await waitUntil(until);
let clock = null;
if (eventsFile) {
    const steps = JSON.parse(await readFile(eventsFile, "utf8"));
    for (const step of steps) {
        if (step.until !== undefined) await waitUntil(step.until);
        if (step.eval !== undefined) out.push("eval: " + JSON.stringify(await evaluate(step.eval)));
        if (step.mouse !== undefined) {
            const m = step.mouse;
            const r = await evaluate(
                `(() => { const r = document.querySelector(${JSON.stringify(m.target || "canvas")}).getBoundingClientRect();` +
                    ` return [r.left, r.top]; })()`,
            );
            await send(
                "Input.dispatchMouseEvent",
                { type: m.type, x: r[0] + m.x, y: r[1] + m.y, button: m.button || "left", buttons: m.type === "mouseReleased" ? 0 : { left: 1, right: 2, middle: 4 }[m.button || "left"], clickCount: m.type === "mouseMoved" ? 0 : 1 },
                sessionId,
            );
        }
        if (step.pointer !== undefined) {
            const p = step.pointer;
            if (clock === null) clock = { base: await evaluate("performance.now()"), at: -16 };
            clock.at = p.t ?? clock.at + 16;
            const time = clock.base + clock.at;
            await evaluate(
                `(() => { const p = ${JSON.stringify(p)}; const t = document.querySelector(p.target || "canvas");` +
                    ` const r = t.getBoundingClientRect();` +
                    ` const ev = new PointerEvent(p.type, {bubbles: true, cancelable: true, pointerId: 1,` +
                    ` pointerType: p.pointerType || "pen", isPrimary: true, clientX: r.left + p.x, clientY: r.top + p.y,` +
                    ` pressure: p.pressure ?? 0.5, tiltX: p.tiltX ?? 0, tiltY: p.tiltY ?? 0, twist: p.twist ?? 0,` +
                    ` button: p.button ?? 0, buttons: p.type === "pointerup" ? 0 : 1});` +
                    ` Object.defineProperty(ev, "timeStamp", {value: ${time}}); t.dispatchEvent(ev); })()`,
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
await finish(0);
