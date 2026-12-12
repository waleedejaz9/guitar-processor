// Screenshots of Patch Lab in headless Chrome, for UI checks (used by the ui-qa agent).
//
//   node tests/ui/screenshot.mjs <url> <out.png> [width=1280] [js=""] [waitMs=2500] [theme=""]
//
// js runs in the page after it loads (as the body of an async function; its return value is
// printed as RESULT ...), so a script can click through a flow before the picture is taken.
// width < 600 emulates a phone. theme sets the site's own theme (light, dark, stage, tweed).
// confirm() dialogs are answered "yes" (and logged), since headless Chrome can't click them.
// Page errors and console output are printed after the screenshot. Needs Chrome; set CHROME
// to its path if it isn't in the usual Windows place. Node 22+ (global WebSocket).
import { spawn } from "node:child_process";
import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const [, , url, out, w = "1280", js = "", wait = "2500", theme = ""] = process.argv;
if (!url || !out) {
  console.error("usage: node tests/ui/screenshot.mjs <url> <out.png> [width] [js] [waitMs] [theme]");
  process.exit(2);
}
const chrome = process.env.CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const port = 9300 + Math.floor(Math.random() * 500);
const proc = spawn(chrome, ["--headless=new", `--remote-debugging-port=${port}`, `--user-data-dir=${mkdtempSync(join(tmpdir(), "cdp-"))}`,
  `--window-size=${w},900`, "--hide-scrollbars", "about:blank"], { stdio: "ignore" });
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
try {
  let targets = [];
  for (let i = 0; i < 50 && !targets.length; i++) {
    try { targets = await (await fetch(`http://127.0.0.1:${port}/json`)).json(); } catch { /* not up yet */ }
    if (!targets.length) await sleep(200);
  }
  const ws = new WebSocket(targets.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((r) => (ws.onopen = r));
  let id = 0;
  const pending = new Map(), logs = [];
  ws.onmessage = (m) => {
    const d = JSON.parse(m.data);
    if (d.id && pending.has(d.id)) { pending.get(d.id)(d); pending.delete(d.id); }
    if (d.method === "Runtime.exceptionThrown") logs.push("PAGE ERROR " + (d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text));
    if (d.method === "Log.entryAdded") logs.push("LOG " + d.params.entry.text);
    if (d.method === "Runtime.consoleAPICalled") logs.push("console " + d.params.args.map((a) => a.value ?? a.description).join(" "));
  };
  const send = (method, params = {}) => new Promise((r) => { const i = ++id; pending.set(i, r); ws.send(JSON.stringify({ id: i, method, params })); });
  const run = async (expr) => {
    const x = (await send("Runtime.evaluate", { expression: expr, awaitPromise: true, returnByValue: true })).result;
    if (x?.exceptionDetails) console.log("SCRIPT ERROR", x.exceptionDetails.exception?.description || x.exceptionDetails.text);
    return x?.result;
  };
  await send("Page.enable"); await send("Runtime.enable"); await send("Log.enable");
  // Headless Chrome can't answer dialogs: say yes to confirm() and log alert()/prompt().
  await send("Page.addScriptToEvaluateOnNewDocument", { source:
    "window.confirm = (m) => { console.log('confirm: ' + m); return true; }; window.alert = (m) => console.log('alert: ' + m); window.prompt = () => null;" });
  if (Number(w) < 600) await send("Emulation.setDeviceMetricsOverride", { width: Number(w), height: 900, deviceScaleFactor: 1, mobile: true });
  if (theme) {
    await send("Page.addScriptToEvaluateOnNewDocument", { source: `try { localStorage.setItem("theme", ${JSON.stringify(theme)}); } catch {}` });
  }
  await send("Page.navigate", { url });
  await sleep(Number(wait));
  if (js) {
    const r = await run(`(async () => { ${js} })()`);
    console.log("RESULT", JSON.stringify(r?.value ?? r?.description ?? r));
    await sleep(1200);
  }
  const h = (await run("document.documentElement.scrollHeight")).value;
  const { result } = await send("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
    clip: { x: 0, y: 0, width: Number(w), height: Math.min(h, 7000), scale: 1 } });
  writeFileSync(out, Buffer.from(result.data, "base64"));
  if (logs.length) console.log(logs.join("\n"));
  ws.close();
} finally {
  proc.kill();
}
