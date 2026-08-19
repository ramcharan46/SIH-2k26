import { writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const debuggingPort = process.env.CHROME_DEBUG_PORT || "9222";
const viewportWidth = Number(process.env.VIEWPORT_WIDTH || "1365");
const viewportHeight = Number(process.env.VIEWPORT_HEIGHT || "900");
const outputPath =
  process.env.SCREENSHOT_PATH ||
  fileURLToPath(new URL("../prototype-result.png", import.meta.url));
const title = process.env.TEST_TITLE || "Namascar Bharat";

const target = await fetch(
  `http://127.0.0.1:${debuggingPort}/json/new?${encodeURIComponent(
    "http://127.0.0.1:8000",
  )}`,
  { method: "PUT" },
).then((response) => response.json());

const socket = new WebSocket(target.webSocketDebuggerUrl);
const pending = new Map();
let nextId = 1;

await new Promise((resolve, reject) => {
  socket.addEventListener("open", resolve, { once: true });
  socket.addEventListener("error", reject, { once: true });
});

socket.addEventListener("message", (event) => {
  const message = JSON.parse(event.data);
  if (!message.id || !pending.has(message.id)) return;
  const { resolve, reject } = pending.get(message.id);
  pending.delete(message.id);
  if (message.error) reject(new Error(message.error.message));
  else resolve(message.result);
});

function send(method, params = {}) {
  const id = nextId++;
  return new Promise((resolve, reject) => {
    pending.set(id, { resolve, reject });
    socket.send(JSON.stringify({ id, method, params }));
  });
}

const wait = (milliseconds) =>
  new Promise((resolve) => setTimeout(resolve, milliseconds));

await send("Page.enable");
await send("Runtime.enable");
await send("Emulation.setDeviceMetricsOverride", {
  width: viewportWidth,
  height: viewportHeight,
  deviceScaleFactor: 1,
  mobile: viewportWidth <= 660,
});
await send("Page.navigate", { url: "http://127.0.0.1:8000" });
await wait(3500);

await send("Runtime.evaluate", {
  expression: `
    (() => {
      const input = document.querySelector("#title");
      input.value = ${JSON.stringify(title)};
      input.dispatchEvent(new Event("input", { bubbles: true }));
      document.querySelector("#verification-form").requestSubmit();
    })()
  `,
  awaitPromise: true,
});
await wait(3000);

const domState = await send("Runtime.evaluate", {
  expression: `JSON.stringify({
    status: document.querySelector("#service-status").textContent.trim(),
    resultHidden: document.querySelector("#verification-result").hidden,
    decision: document.querySelector("#decision-badge").textContent.trim(),
    reason: document.querySelector("#reason-title").textContent.trim(),
    probability: document.querySelector("#probability-value").textContent.trim(),
    matches: document.querySelectorAll(".match").length,
    error: document.querySelector("#error-message").textContent.trim()
  })`,
  returnByValue: true,
});

const screenshot = await send("Page.captureScreenshot", {
  format: "png",
  captureBeyondViewport: false,
});
writeFileSync(outputPath, Buffer.from(screenshot.data, "base64"));
console.log(domState.result.value);
console.log(outputPath);
socket.close();
