import { useCallback, useEffect, useRef, useState } from "react";
import { ask, type ChatTurn } from "./api";
import { deleteChat, loadChats, newChat, saveChat } from "./chats";
import { type Style, STYLES } from "./styles";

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
let nextId = Date.now(); // keeps new ids clear of the ones in saved chats

/** Lives in App, so switching to mission control and back doesn't lose the conversation. */
export function useChat(demo: boolean, model: string) {
  const [saved, setSaved] = useState(loadChats);
  const [chat, setChat] = useState(() => saved[0] ?? newChat());
  const [storageFull, setStorageFull] = useState(false);
  const [useCache, setUseCache] = useState(false);
  const running = useRef<AbortController>(null);
  const { messages, style } = chat;
  const busy = messages.at(-1)?.state === "streaming";

  // Saved when a message is added or finished, not for every word that arrives.
  useEffect(() => {
    if (!chat.messages.length) return;
    setStorageFull(!saveChat(chat));
    setSaved(loadChats());
  }, [chat.id, chat.style, chat.updated, busy]);

  async function send(content: string, before: Message[]) {
    const abort = new AbortController();
    running.current = abort;
    const started = performance.now();
    const question: Message = { id: nextId++, role: "user", content, state: "done" };
    const id = nextId++;
    const answer: Message = { id, role: "assistant", content: "", state: "streaming" };
    setChat((c) => ({ ...c, updated: Date.now(), messages: [...before, question, answer] }));
    // Matching on id means a late word can't land in a different chat.
    const update = (change: (m: Message) => Partial<Message>) =>
      setChat((c) => ({
        ...c,
        messages: c.messages.map((m) => (m.id === id ? { ...m, ...change(m) } : m)),
      }));

    // A question without a finished answer would confuse the model, so leave both out.
    const context = before.filter((m, i) => {
      const reply = m.role === "assistant" ? m : before[i + 1];
      return reply?.state === "done" && reply.content;
    });
    const turns: ChatTurn[] = [...context, question]
      .slice(-HISTORY + 1)
      .map((m) => ({ role: m.role, content: m.content }));
    const { instruction } = STYLES[style];
    if (instruction) turns.unshift({ role: "system", content: instruction });
    try {
      const finish = await ask({
        demo,
        model,
        useCache,
        signal: abort.signal,
        messages: turns,
        onStart: (requestId, provider) => update(() => ({ requestId, provider })),
        onText: (text) => update((m) => ({ content: m.content + text })),
      });
      const ms = performance.now() - started;
      update(() => ({ state: "done", cutShort: finish === "length", ms }));
    } catch (error) {
      if (abort.signal.aborted) update(() => ({ state: "stopped" }));
      else update(() => ({ state: "failed", error: (error as Error).message }));
    }
  }

  /** Asks the last question again, replacing its answer. Stable, so finished messages can skip renders. */
  const retry = useCallback(() => {
    const question = messages.at(-2);
    if (question) send(question.content, messages.slice(0, -2));
  }, [messages, style, demo, model, useCache]);

  function leave() {
    if (!busy) return;
    running.current?.abort();
    saveChat(chat); // keep the part of the answer that has arrived
  }

  return {
    id: chat.id,
    messages,
    style,
    saved,
    storageFull,
    busy,
    useCache,
    setUseCache,
    setStyle: (next: Style) => setChat((c) => ({ ...c, style: next })),
    send: (content: string) => send(content, messages),
    retry,
    stop: () => running.current?.abort(),
    startNew: () => {
      leave();
      setChat(newChat(style));
      setSaved(loadChats());
    },
    open: (id: string) => {
      leave();
      const chats = loadChats();
      const found = chats.find((c) => c.id === id);
      if (found) setChat(found);
      setSaved(chats);
    },
    remove: (id: string) => {
      if (id === chat.id) {
        running.current?.abort();
        setChat(newChat(style));
      }
      deleteChat(id);
      setSaved(loadChats());
    },
  };
}
