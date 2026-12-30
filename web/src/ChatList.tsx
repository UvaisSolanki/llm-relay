import { useState } from "react";
import { titleOf } from "./chats";
import type { useChat } from "./useChat";

export function ChatList({ chat }: { chat: ReturnType<typeof useChat> }) {
  const [expanded, setExpanded] = useState(false); // small screens only, see style.css
  const [deleting, setDeleting] = useState("");

  return (
    <nav className={expanded ? "chats expanded" : "chats"} aria-label="Chats">
      <div className="chats-head">
        <button
          onClick={() => {
            chat.startNew();
            setExpanded(false);
          }}
        >
          New chat
        </button>
        <button className="quiet toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
          Saved chats ({chat.saved.length})
        </button>
      </div>
      <div className="chats-body">
        <ul>
          {chat.saved.map((c) => (
            <li key={c.id} className={c.id === chat.id ? "current" : ""}>
              <button
                className="open"
                aria-current={c.id === chat.id}
                onClick={() => {
                  chat.open(c.id);
                  setExpanded(false);
                }}
              >
                {titleOf(c)}
              </button>
              {deleting === c.id ? (
                <div className="confirm">
                  <button className="link" autoFocus onClick={() => chat.remove(c.id)}>
                    Delete for good
                  </button>
                  <button className="link" onClick={() => setDeleting("")}>
                    Keep
                  </button>
                </div>
              ) : (
                <button
                  className="delete"
                  aria-label={`Delete chat: ${titleOf(c)}`}
                  onClick={() => setDeleting(c.id)}
                >
                  ×
                </button>
              )}
            </li>
          ))}
        </ul>
        <p>
          {chat.storageFull
            ? "This browser's storage is full. Delete a chat to save new messages."
            : "Chats are saved in this browser only."}
        </p>
      </div>
    </nav>
  );
}
