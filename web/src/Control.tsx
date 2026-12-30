import type { Provider, RelayEvent, RelayRequest } from "./api";
import { Levers } from "./Levers";
import { Track } from "./Track";

const OUTCOMES: Record<string, string> = {
  ok: "answered",
  hit: "hit",
  timeout: "timed out",
  unreachable: "unreachable",
  connection_lost: "connection lost",
  stream_cut_short: "cut off",
  skipped_circuit_open: "skipped",
  simulated_outage: "down",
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

type Props = {
  providers: Provider[];
  rows: RelayRequest[];
  listen: (fn: (e: RelayEvent) => void) => () => void;
  traffic?: { on: boolean; set: (on: boolean) => void };
};

export function Control({ providers, rows, listen, traffic }: Props) {
  const finished = rows.filter((r) => r.status !== "pending");
  const answered = finished.filter((r) => ["ok", "cached"].includes(r.status)).length;
  const rerouted = finished.filter((r) => r.status === "ok" && r.attempts.length > 1).length;

  return (
    <main className="control">
      <section className="board" aria-label="Providers">
        <Track providers={providers} listen={listen} />
        <Levers providers={providers} />
      </section>
      {traffic && (
        <label className="check">
          <input
            type="checkbox"
            checked={traffic.on}
            onChange={(e) => traffic.set(e.target.checked)}
          />
          Keep sending requests
        </label>
      )}
      <section aria-labelledby="log">
        <div className="log-head">
          <h1 id="log">Requests</h1>
          {finished.length > 0 && (
            <p>
              Last {finished.length}: {answered} answered, {rerouted} of them rerouted,{" "}
              {finished.length - answered} not answered
            </p>
          )}
        </div>
        {rows.length ? <Log rows={rows} /> : <p>No requests yet. Send a message in Chat.</p>}
      </section>
    </main>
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
