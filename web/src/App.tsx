import { useCallback, useEffect, useRef, useState } from "react";
import {
  ask,
  getOverview,
  type Mode,
  type Overview,
  type RelayEvent,
  type RelayRequest,
  saveToken,
  setMode,
  Unauthorized,
  watchEvents,
} from "./api";
import { Track } from "./Track";

const MAX_ROWS = 50;
const OUTCOMES: Record<string, string> = {
  ok: "answered",
  hit: "hit",
  timeout: "timed out",
  unreachable: "unreachable",
  connection_lost: "connection lost",
  stream_cut_short: "cut off",
  skipped_circuit_open: "skipped",
  http_429: "rate limited",
};
const STATUSES: Record<string, string> = {
  ok: "Answered",
  cached: "From cache",
  pending: "Running",
  failed: "Failed",
  interrupted: "Cut off",
  rejected: "Rejected",
  client_disconnected: "Caller left",
};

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

  if (locked)
    return (
      <Unlock
        onUnlock={() => {
          setLocked(false);
          setSession((s) => s + 1);
        }}
      />
    );
  if (!overview) return <p className="notice">Connecting to the relay…</p>;

  const finished = rows.filter((r) => r.status !== "pending");
  const rerouted = finished.filter((r) => r.status === "ok" && r.attempts.length > 1).length;
  const answered = finished.filter((r) => ["ok", "cached"].includes(r.status)).length;

  return (
    <main>
      <header>
        <h1>LLM Relay</h1>
        <p role="status" className={live ? "live" : "lost"}>
          {live ? "Live" : "Connection lost, retrying"}
        </p>
      </header>

      <section aria-label="Providers" className="board">
        <Track providers={overview.providers} listen={listen} />
        <div className="levers">
          {overview.providers
            .filter((p) => p.mode)
            .map((p) => (
              <Lever key={p.name} name={p.name} mode={p.mode!} />
            ))}
        </div>
      </section>

      {overview.demo && <Traffic model={overview.models[0] ?? "demo"} />}

      <section aria-labelledby="log">
        <div className="log-head">
          <h2 id="log">Requests</h2>
          <p>
            Last {finished.length}: {answered} answered, {rerouted} of them rerouted,{" "}
            {finished.length - answered} not answered
          </p>
        </div>
        {rows.length ? <Log rows={rows} /> : <p>Send a request to see its route here.</p>}
      </section>
    </main>
  );
}

function Lever({ name, mode }: { name: string; mode: Mode }) {
  const [error, setError] = useState(false);
  const labels: Record<Mode, string> = { ok: "Running", down: "Down", hang: "Not replying" };

  async function pull(next: Mode) {
    setError(false);
    try {
      await setMode(name, next);
    } catch {
      setError(true);
    }
  }

  return (
    <fieldset className="lever">
      <legend>{name}</legend>
      {(Object.keys(labels) as Mode[]).map((m) => (
        <label key={m} className={m}>
          <input type="radio" name={name} checked={mode === m} onChange={() => pull(m)} />
          {labels[m]}
        </label>
      ))}
      {error && <p role="alert">Could not reach {name}.</p>}
    </fieldset>
  );
}

function Traffic({ model }: { model: string }) {
  const [steady, setSteady] = useState(false);
  const [useCache, setUseCache] = useState(false);
  const [question, setQuestion] = useState("Why do trains need signals?");
  const [answer, setAnswer] = useState("");
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!steady) return;
    const timer = setInterval(() => {
      if (!document.hidden) ask(model, "Steady traffic", false, () => {}).catch(() => {});
    }, 700);
    return () => clearInterval(timer);
  }, [steady, model]);

  async function send(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setAnswer("");
    setNote("");
    try {
      const provider = await ask(model, question, useCache, (text) => setAnswer((a) => a + text));
      setNote(`Answered by ${provider}`);
    } catch (error) {
      setNote((error as Error).message);
    }
    setBusy(false);
  }

  return (
    <section className="traffic" aria-label="Send traffic">
      <form onSubmit={send}>
        <label htmlFor="question">Ask through the relay</label>
        <div className="row">
          <input
            id="question"
            value={question}
            maxLength={200}
            required
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button disabled={busy}>Send request</button>
        </div>
        <label className="steady">
          <input type="checkbox" checked={useCache} onChange={(e) => setUseCache(e.target.checked)} />
          Reuse answers to similar questions
        </label>
        <label className="steady">
          <input type="checkbox" checked={steady} onChange={(e) => setSteady(e.target.checked)} />
          Keep sending requests
        </label>
      </form>
      <div className="answer" aria-live="polite">
        <p>{answer || "The answer streams in here."}</p>
        {note && <p className="note">{note}</p>}
      </div>
    </section>
  );
}

function Log({ rows }: { rows: RelayRequest[] }) {
  return (
    <div className="scroll">
      <table>
        <thead>
          <tr>
            <th>Result</th>
            <th>Route taken</th>
            <th className="num">Time</th>
            <th className="num">Cost</th>
            <th>Key</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td className={`result ${r.status}`}>{STATUSES[r.status] ?? r.status}</td>
              <td>
                <ol className="route">
                  {r.attempts.map((a, i) => (
                    <li key={i} className={a.outcome}>
                      {a.provider} {OUTCOMES[a.outcome] ?? a.outcome.replace("http_", "error ")}
                    </li>
                  ))}
                </ol>
              </td>
              <td className="num">{r.status === "pending" ? "" : `${r.latency_ms} ms`}</td>
              <td className="num">
                {r.status === "pending" ? "" : `$${(r.cost_nanos / 1e9).toFixed(6)}`}
              </td>
              <td>{r.key}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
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
        <button>Open dashboard</button>
      </div>
      <p>It is the ADMIN_TOKEN value the server was started with.</p>
    </form>
  );
}
