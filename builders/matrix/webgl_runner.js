// The glsl matrix kit's app (node, CommonJS), after the line `const FS = String.raw`...`;` giving the fragment
// shader: draws it on one pixel in headless chromium's WebGL2 (over the DevTools protocol) and exits with its
// verdict: 0 when the pixel is green (every check passed), its red channel (the failed check's index) when red,
// 100 when the shader doesn't compile or link (its log printed). Chromium is $CHROMIUM (default: chromium on PATH).
const { spawn } = require("node:child_process");
const { mkdtempSync, rmSync } = require("node:fs");
const { join } = require("node:path");
const { tmpdir } = require("node:os");

const VS = `#version 300 es
void main() {
    float x = float((gl_VertexID & 1) << 2) - 1.0;
    float y = float((gl_VertexID & 2) << 1) - 1.0;
    gl_Position = vec4(x, y, 0.0, 1.0);
}`;

const draw = (vs, fs) => {
    const canvas = document.createElement("canvas");
    canvas.width = 1;
    canvas.height = 1;
    const gl = canvas.getContext("webgl2");
    const shader = (kind, src) => {
        const s = gl.createShader(kind);
        gl.shaderSource(s, src);
        gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s) + "\n" + src);
        return s;
    };
    const program = gl.createProgram();
    gl.attachShader(program, shader(gl.VERTEX_SHADER, vs));
    gl.attachShader(program, shader(gl.FRAGMENT_SHADER, fs));
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(program));
    gl.useProgram(program);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
    const px = new Uint8Array(4);
    gl.readPixels(0, 0, 1, 1, gl.RGBA, gl.UNSIGNED_BYTE, px);
    return Array.from(px);
};

const main = async () => {
    const profile = mkdtempSync(join(process.env.TMPDIR || tmpdir(), "chromium-"));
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
    const ws = new WebSocket(wsUrl);
    await new Promise((ok) => ws.addEventListener("open", ok));
    let nextId = 1;
    const pending = new Map();
    ws.addEventListener("message", (m) => {
        const msg = JSON.parse(m.data);
        if (msg.id && pending.has(msg.id)) {
            const { ok, fail } = pending.get(msg.id);
            pending.delete(msg.id);
            if (msg.error) fail(new Error(JSON.stringify(msg.error)));
            else ok(msg.result);
        }
    });
    const send = (method, params, sessionId) =>
        new Promise((ok, fail) => {
            const id = nextId++;
            pending.set(id, { ok, fail });
            ws.send(JSON.stringify({ id, method, params, sessionId }));
        });
    const { targetId } = await send("Target.createTarget", { url: "about:blank" });
    const { sessionId } = await send("Target.attachToTarget", { targetId, flatten: true });
    const r = await send(
        "Runtime.evaluate",
        { expression: `(${draw})(${JSON.stringify(VS)}, ${JSON.stringify(FS)})`, returnByValue: true },
        sessionId,
    );
    await new Promise((ok) => {
        chrome.on("exit", ok);
        chrome.kill();
    });
    // chromium's helpers may still be writing into the profile as it goes (ENOTEMPTY): removal retries, as
    // tests/tools/browser.mjs does
    rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
    if (r.exceptionDetails) {
        const d = r.exceptionDetails;
        console.error(d.exception ? d.exception.description : d.text);
        return 100;
    }
    const [red, green] = r.result.value;
    return green === 255 ? 0 : red;
};

main().then(
    (status) => process.exit(status),
    (err) => {
        console.error(err);
        process.exit(100);
    },
);
