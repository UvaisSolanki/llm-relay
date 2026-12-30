import { useCallback, useEffect, useRef, useState } from "react";
import {
  ask,
  getOverview,
  type Overview,
  type RelayEvent,
  type RelayRequest,
  saveToken,
  Unauthorized,
  watchEvents,
} from "./api";
import { Chat } from "./Chat";
import { Control } from "./Control";
import { useChat } from "./useChat";

const MAX_ROWS = 50;
const readPage = () => (location.hash === "#control" ? "control" : "chat");

function applyEvent(rows: RelayRequest[], e: RelayEvent): RelayRequest[] {
  if (e.type === "request") {
    const row = { ...e, provider: null, status: "pending", attempts: [], cost_nanos: 0, latency_ms: 0 };
    return [row, ...rows].slice(0, MAX_ROWS);
  }
  if (e.type === "attempt")
    return rows.map((r) => (r.id === e.id ? { ...r, attempts: [...r.attempts, e] } : r));
  if (e.type === "done") return rows.map((r) => (r.id === e.id ? { ...r, ...e } : r));
  return rows;
}

export function App() {
  const [overview, setOverview] = useState<Overview>();
  const [rows, setRows] = useState<RelayRequest[]>([]);
  const [live, setLive] = useState(false);
  const [locked, setLocked] = useState(false);
  const [session, setSession] = useState(0);
  const [page, setPage] = useState(readPage);
  const [picked, setPicked] = useState<string>();
  const [traffic, setTraffic] = useState(false);
  const demo = overview?.demo ?? false;
  const models = overview?.models ?? {};
  const model = picked && models[picked] ? picked : (Object.keys(models)[0] ?? "");
  const chat = useChat(demo, model);
  const listeners = useRef(new Set<(e: RelayEvent) => void>());

  const listen = useCallback((fn: (e: RelayEvent) => void) => {
    listeners.current.add(fn);
    return () => void listeners.current.delete(fn);
  }, []);

  useEffect(() => {
    const abort = new AbortController();
    (async () => {
      while (!abort.signal.aborted) {
        try {
          const fresh = await getOverview();
          setOverview(fresh);
          setRows(fresh.requests);
          for await (const e of watchEvents(abort.signal)) {
            setLive(true);
            if (e.type === "providers") setOverview((o) => o && { ...o, providers: e.providers });
            else setRows((r) => applyEvent(r, e));
            listeners.current.forEach((fn) => fn(e));
          }
        } catch (error) {
          if (error instanceof Unauthorized) return setLocked(true);
        }
        setLive(false);
        await new Promise((r) => setTimeout(r, 1500));
      }
    })();
    return () => abort.abort();
  }, [session]);

  useEffect(() => {
    const onHash = () => setPage(readPage());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    // Demo only: with real providers this would spend money.
    if (!traffic || !demo) return;
    const messages = [{ role: "user" as const, content: "Steady traffic" }];
    const timer = setInterval(() => {
      if (!document.hidden) ask({ demo, model, messages }).catch(() => {});
    }, 700);
    return () => clearInterval(timer);
  }, [traffic, demo, model]);

  if (locked)
    return (
      <Unlock
        onUnlock={() => {
          setLocked(false);
          setSession((s) => s + 1);
        }}
      />
    );
  if (!overview) return <p className="notice">Connecting to the relay</p>;

  const providers = (models[model] ?? []).flatMap(
    (name) => overview.providers.find((p) => p.name === name) ?? [],
  );

  return (
    <>
      <header>
        <a className="brand" href="#chat">
          <svg viewBox="0 0 44 28" aria-hidden="true">
            <path d="M2 14 H16 L26 5 H42 M16 14 L26 23 H42" />
            <circle cx="16" cy="14" r="4.5" />
          </svg>
          LLM Relay
        </a>
        <nav aria-label="Pages">
          <a href="#chat" aria-current={page === "chat" ? "page" : undefined}>
            Chat
          </a>
          <a href="#control" aria-current={page === "control" ? "page" : undefined}>
            Mission control
          </a>
        </nav>
        {Object.keys(models).length > 1 && (
          <label className="model">
            Model
            <select value={model} onChange={(e) => setPicked(e.target.value)}>
              {Object.keys(models).map((m) => (
                <option key={m}>{m}</option>
              ))}
            </select>
          </label>
        )}
        <p role="status" className={live ? "live" : "lost"}>
          {live ? "Live" : "Reconnecting"}
        </p>
      </header>
      {page === "chat" ? (
        <Chat chat={chat} providers={providers} rows={rows} listen={listen} />
      ) : (
        <Control
          providers={providers}
          rows={rows}
          listen={listen}
          traffic={demo ? { on: traffic, set: setTraffic } : undefined}
        />
      )}
    </>
  );
}

function Unlock({ onUnlock }: { onUnlock: () => void }) {
  return (
    <form
      className="notice"
      onSubmit={(e) => {
        e.preventDefault();
        saveToken(String(new FormData(e.currentTarget).get("token")));
        onUnlock();
      }}
    >
      <label htmlFor="token">Admin token</label>
      <div className="row">
        <input id="token" name="token" type="password" required autoFocus />
        <button>Open LLM Relay</button>
      </div>
      <p>It is the ADMIN_TOKEN value in the .env file.</p>
    </form>
  );
}
