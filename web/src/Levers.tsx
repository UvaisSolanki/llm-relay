import { useState } from "react";
import { type Mode, type Provider, setMode } from "./api";

const LABELS: Record<Mode, string> = { ok: "Running", down: "Down", hang: "Not replying" };

export function Levers({ providers }: { providers: Provider[] }) {
  return (
    <div className="levers">
      {providers.map((p) => (
        <Lever key={p.name} provider={p} />
      ))}
      {providers.some((p) => !p.fake) && (
        <p>Down only pretends: the relay acts as if the provider failed.</p>
      )}
    </div>
  );
}

function Lever({ provider: { name, mode, fake } }: { provider: Provider }) {
  const [error, setError] = useState(false);
  const modes: Mode[] = fake ? ["ok", "down", "hang"] : ["ok", "down"];

  return (
    <fieldset className="lever">
      <legend>{name}</legend>
      <div>
        {modes.map((m) => (
          <label key={m} className={m}>
            <input
              type="radio"
              name={name}
              checked={mode === m}
              onChange={() =>
                setMode(name, m).then(
                  () => setError(false),
                  () => setError(true),
                )
              }
            />
            {LABELS[m]}
          </label>
        ))}
      </div>
      {error && <p role="alert">Could not reach {name}.</p>}
    </fieldset>
  );
}
