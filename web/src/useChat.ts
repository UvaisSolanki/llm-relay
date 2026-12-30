import { useCallback, useRef, useState } from "react";
import { ask, type ChatTurn } from "./api";

export type Message = ChatTurn & {
  id: number;
  state: "done" | "streaming" | "stopped" | "failed";
  error?: string;
  cutShort?: boolean;
  requestId?: string;
  provider?: string;
  ms?: number;
};

const HISTORY = 20; // messages sent as context, so long chats don't grow in cost without limit
let nextId = 1;

/** Lives in App, so switching to mission control and back doesn't lose the conversation. */
export function useChat(demo: boolean, model: string) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [useCache, setUseCache] = useState(false);
  const running = useRef<AbortController>(null);
  const busy = messages.at(-1)?.state === "streaming";

  const send = useCallback(
    async (content: string, before: Message[]) => {
      const abort = new AbortController();
      running.current = abort;
      const started = performance.now();
      const question: Message = { id: nextId++, role: "user", content, state: "done" };
      const id = nextId++;
      setMessages([...before, question, { id, role: "assistant", content: "", state: "streaming" }]);
      const update = (change: (m: Message) => Partial<Message>) =>
        setMessages((all) => all.map((m) => (m.id === id ? { ...m, ...change(m) } : m)));

      // A question without a finished answer would confuse the model, so leave both out.
      const context = before.filter((m, i) => {
        const answer = m.role === "assistant" ? m : before[i + 1];
        return answer?.state === "done" && answer.content;
      });
      const turns = [...context, question].slice(-HISTORY + 1);
      try {
        const finish = await ask({
          demo,
          model,
          useCache,
          signal: abort.signal,
          messages: turns.map((m) => ({ role: m.role, content: m.content })),
          onStart: (requestId, provider) => update(() => ({ requestId, provider })),
          onText: (text) => update((m) => ({ content: m.content + text })),
        });
        const ms = performance.now() - started;
        update(() => ({ state: "done", cutShort: finish === "length", ms }));
      } catch (error) {
        if (abort.signal.aborted) update(() => ({ state: "stopped" }));
        else update(() => ({ state: "failed", error: (error as Error).message }));
      }
    },
    [demo, model, useCache],
  );

  return {
    messages,
    busy,
    useCache,
    setUseCache,
    send: (content: string) => send(content, messages),
    /** Asks the last question again, replacing its answer. */
    retry: () => {
      const question = messages.at(-2);
      if (question) send(question.content, messages.slice(0, -2));
    },
    stop: () => running.current?.abort(),
    clear: () => {
      running.current?.abort();
      setMessages([]);
    },
  };
}
