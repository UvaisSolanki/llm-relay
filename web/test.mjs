// Opens src/Chat.test.tsx in headless Chrome and waits for it to report back.
import { spawn } from "node:child_process";
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { createServer } from "vite";

const chrome =
  process.env.CHROME ??
  { win32: "C:/Program Files/Google/Chrome/Application/chrome.exe",
    darwin: "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" }[process.platform] ??
  "google-chrome";

const { promise, resolve } = Promise.withResolvers();
const page = {
  name: "test-page",
  configureServer(server) {
    server.middlewares.use("/result", async (request, response) => {
      let body = "";
      for await (const chunk of request) body += chunk;
      response.end();
      resolve(body);
    });
    server.middlewares.use("/test", async (_, response) => {
      const html = `<div id="root"></div><script type="module" src="/src/Chat.test.tsx"></script>`;
      response.setHeader("content-type", "text/html");
      response.end(await server.transformIndexHtml("/test", html));
    });
  },
};
const server = await createServer({
  plugins: [page],
  server: { host: "127.0.0.1", port: 5199, proxy: {} },
  logLevel: "error",
});
await server.listen();

const profile = mkdtempSync(join(tmpdir(), "relay-test-"));
const browser = spawn(chrome, [
  "--headless=new", "--no-first-run", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
  `${server.resolvedUrls.local[0]}test`,
]);
const closed = new Promise((done) => browser.once("close", done));
browser.once("error", (error) => resolve(`Could not start Chrome: ${error.message}`));
setTimeout(() => resolve("Timed out after 60 seconds"), 60_000).unref();

const result = await promise;
console.log(result === "ok" ? "ok: the diagram survives provider updates" : `FAILED: ${result}`);
process.exitCode = result === "ok" ? 0 : 1;
if (browser.pid) {
  browser.kill();
  await closed;
}
await server.close();
try {
  rmSync(profile, { recursive: true, force: true, maxRetries: 10, retryDelay: 100 });
} catch {
  // Windows can hold a file in the temporary folder for a moment longer.
}
