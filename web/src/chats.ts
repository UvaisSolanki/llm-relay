import type { Message } from "./useChat";
import type { Style } from "./styles";

export type SavedChat = {
  id: string;
  updated: number;
  style: Style;
  messages: Message[];
};

const PREFIX = "relay-chat:";
const MAX_CHATS = 50;

export const newChat = (style: Style = "balanced"): SavedChat => ({
  id: `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
  updated: Date.now(),
  style,
  messages: [],
});

export const titleOf = (chat: SavedChat) => chat.messages[0]?.content.slice(0, 80) ?? "New chat";

/** Newest first. One storage entry per chat, so two open tabs don't overwrite each other. */
export function loadChats(): SavedChat[] {
  const chats: SavedChat[] = [];
  for (const key of Object.keys(localStorage)) {
    if (!key.startsWith(PREFIX)) continue;
    try {
      chats.push(JSON.parse(localStorage.getItem(key)!));
    } catch {
      localStorage.removeItem(key); // unreadable, so it can't be shown or recovered
    }
  }
  return chats.sort((a, b) => b.updated - a.updated);
}

/** Returns false if the browser refused, for example because its storage is full. */
export function saveChat(chat: SavedChat): boolean {
  // An answer still being written would look stuck if the page were reopened.
  const messages = chat.messages.map((m) =>
    m.state === "streaming" ? { ...m, state: "stopped" as const } : m,
  );
  try {
    localStorage.setItem(PREFIX + chat.id, JSON.stringify({ ...chat, messages }));
  } catch {
    return false;
  }
  loadChats().slice(MAX_CHATS).forEach((old) => deleteChat(old.id));
  return true;
}

export const deleteChat = (id: string) => localStorage.removeItem(PREFIX + id);
