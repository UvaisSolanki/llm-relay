export type Circuit = "closed" | "open" | "half_open";
export type Mode = "ok" | "down" | "hang";
export type Provider = { name: string; fake: boolean; mode: Mode; circuit: Circuit };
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
  models: Record<string, string[]>; // model -> its providers, first choice first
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

export type ChatTurn = { role: "system" | "user" | "assistant"; content: string };
type Ask = {
  demo: boolean;
  model: string;
  messages: ChatTurn[];
  useCache?: boolean;
  signal?: AbortSignal;
  onStart?: (requestId: string, provider: string) => void;
  onText?: (text: string) => void;
};

/** Streams one answer. Resolves with the finish reason: "length" means it was cut short. */
export async function ask({ demo, model, messages, useCache, signal, onStart, onText }: Ask) {
  // The demo key is public. Otherwise the dashboard token doubles as a key with its own budget.
  const key = demo ? "rk_demo" : sessionStorage.getItem(TOKEN);
  const response = await fetch("/v1/chat/completions", {
    method: "POST",
    signal,
    headers: {
      authorization: `Bearer ${key}`,
      "content-type": "application/json",
      "x-relay-cache": useCache ? "on" : "off",
    },
    body: JSON.stringify({ model, messages, stream: true, max_completion_tokens: 2048 }),
  });
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new Error(body?.error?.message ?? `The relay returned an error (${response.status}).`);
  }
  const header = (name: string) => response.headers.get(name) ?? "";
  onStart?.(header("x-request-id"), header("x-relay-provider"));
  let finish = "";
  for await (const data of readSse(response)) {
    if (data === "[DONE]") return finish;
    const chunk = JSON.parse(data);
    if (chunk.error) throw new Error(chunk.error.message);
    const choice = chunk.choices[0];
    onText?.(choice?.delta.content ?? "");
    finish = choice?.finish_reason ?? finish;
  }
  throw new Error("The connection to the relay was lost.");
}
