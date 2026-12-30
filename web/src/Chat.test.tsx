// Runs in a real browser, started by ../test.mjs.
import { createRoot } from "react-dom/client";
import type { Provider } from "./api";
import { Chat } from "./Chat";
import "./style.css";
import type { useChat } from "./useChat";

const frame = () => new Promise((r) => setTimeout(r, 50));
const noop = () => {};

const chat: ReturnType<typeof useChat> = {
  id: "test", style: "visual", saved: [], storageFull: false, busy: false, useCache: false,
  messages: [
    { id: 1, role: "user", content: "Draw it", state: "done" },
    { id: 2, role: "assistant", content: "```mermaid\nflowchart LR\n A --> B\n```", state: "done" },
  ],
  setUseCache: noop, setStyle: noop, send: async () => {}, retry: noop, stop: noop,
  startNew: noop, open: noop, remove: noop,
};
const listen = () => noop;

async function run() {
  const root = createRoot(document.getElementById("root")!);
  const render = (circuit: Provider["circuit"]) =>
    root.render(
      // A new retry each time: the diagram must survive even when its message does re-render.
      <Chat
        chat={{ ...chat, retry: () => {} }}
        providers={[{ name: "alpha", fake: false, mode: "ok", circuit }]}
        rows={[]}
        listen={listen}
      />,
    );
  const nodes = () => [document.querySelector(".diagram"), document.querySelector(".diagram svg")];

  render("closed");
  for (let i = 0; i < 400 && !nodes()[1]; i++) await frame();
  const before = nodes();
  if (!before[1]) throw new Error("The diagram was never drawn");

  for (const circuit of ["open", "half_open", "closed"] as const) {
    render(circuit);
    await frame();
    if (!document.querySelector(`.signal.${circuit}`)) throw new Error("The new state did not render");
    if (nodes().some((node, i) => node !== before[i])) throw new Error("The diagram was replaced");
  }
}

const result = await run().then(() => "ok", (error) => String(error));
await fetch("/result", { method: "POST", body: result });
