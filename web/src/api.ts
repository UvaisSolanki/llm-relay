export type Circuit = "closed" | "open" | "half_open";
export type Mode = "ok" | "down" | "hang";
export type Provider = { name: string; mode: Mode | null; circuit: Circuit };
export type Attempt = { provider: string; outcome: string; at_ms: number };
export type RelayRequest = {
  id: string;
  key: string;
  model: string;
  provider: string | null;
  status: string;
  attempts: Attempt[];
  cost_nanos: number;
  latency_ms: number;
};
export type Overview = {
  demo: boolean;
  models: string[];
  providers: Provider[];
  requests: RelayRequest[];
};
export type RelayEvent =
  | { type: "providers"; providers: Provider[] }
  | { type: "request"; id: string; key: string; model: string }
  | { type: "try"; id: string; provider: string }
  | ({ type: "attempt"; id: string } & Attempt)
  | {
      type: "done";
      id: string;
      provider: string | null;
      status: string;
      cost_nanos: number;
      latency_ms: number;
    };

export class Unauthorized extends Error {}

const TOKEN = "relay-admin-token";
export const saveToken = (token: string) => sessionStorage.setItem(TOKEN, token);

async function admin(path: string, init: RequestInit = {}): Promise<Response> {
  const token = sessionStorage.getItem(TOKEN);
  const headers = new Headers(init.headers);
  if (token) headers.set("authorization", `Bearer ${token}`);
  const response = await fetch(`/admin${path}`, { ...init, headers });
  if (response.status === 401) throw new Unauthorized();
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return response;
}

/** Reads `data:` lines. EventSource can't send an authorization header, so this uses fetch. */
async function* readSse(response: Response): AsyncGenerator<string> {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    const lines = (rest + value).split("\n");
    rest = lines.pop()!;
    for (const line of lines) if (line.startsWith("data:")) yield line.slice(5).trim();
  }
}

export const getOverview = async (): Promise<Overview> => (await admin("/overview")).json();

export async function* watchEvents(signal: AbortSignal): AsyncGenerator<RelayEvent> {
  for await (const data of readSse(await admin("/events", { signal }))) yield JSON.parse(data);
}

export const setMode = (provider: string, mode: Mode) =>
  admin(`/providers/${encodeURIComponent(provider)}/mode`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ mode }),
  });

/** Uses the public demo key, which only works when the server runs in demo mode. */
export async function ask(
  model: string,
  content: string,
  useCache: boolean,
  onText: (text: string) => void,
): Promise<string> {
  const response = await fetch("/v1/chat/completions", {
    method: "POST",
    headers: {
      authorization: "Bearer rk_demo",
      "content-type": "application/json",
      "x-relay-cache": useCache ? "on" : "off",
    },
    body: JSON.stringify({ model, stream: true, messages: [{ role: "user", content }] }),
  });
  if (!response.ok) throw new Error((await response.json()).error.message);
  for await (const data of readSse(response)) {
    if (data === "[DONE]") break;
    const chunk = JSON.parse(data);
    if (chunk.error) throw new Error(chunk.error.message);
    onText(chunk.choices[0]?.delta.content ?? "");
  }
  return response.headers.get("x-relay-provider") ?? "";
}
