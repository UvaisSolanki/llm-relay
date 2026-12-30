import { type ReactElement, useEffect, useRef, useState } from "react";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { Provider, RelayEvent, RelayRequest } from "./api";
import { ChatList } from "./ChatList";
import { Diagram } from "./Diagram";
import { Levers } from "./Levers";
import { type Style, STYLES } from "./styles";
import { Track } from "./Track";
import type { Message, useChat } from "./useChat";

const SUGGESTIONS = [
  "What does an LLM relay do?",
  "Explain a circuit breaker simply",
  "How do streaming answers work?",
  "Write a short poem about railway signals",
];

type Props = {
  chat: ReturnType<typeof useChat>;
  providers: Provider[];
  rows: RelayRequest[];
  listen: (fn: (e: RelayEvent) => void) => () => void;
};

export function Chat({ chat, providers, rows, listen }: Props) {
  const { messages, busy } = chat;
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);

  useEffect(() => {
    // Follow the answer, unless the reader has scrolled up.
    if (pinned.current) scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [messages]);

  useEffect(() => {
    pinned.current = true;
    scroller.current?.scrollTo({ top: scroller.current.scrollHeight });
  }, [chat.id]);

  const send = (text: string) => {
    pinned.current = true;
    chat.send(text);
  };

  return (
    <main className="chat">
      <ChatList chat={chat} />
      <section className="conversation" aria-label="Conversation">
        <div
          className="messages"
          ref={scroller}
          onScroll={(e) => {
            const el = e.currentTarget;
            pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 60;
          }}
        >
          {messages.length ? (
            <ol className="line" aria-live="polite" aria-busy={busy}>
              {messages.map((m, i) => (
                <Stop
                  key={m.id}
                  message={m}
                  request={rows.find((r) => r.id === m.requestId)}
                  onRetry={i === messages.length - 1 ? chat.retry : undefined}
                />
              ))}
            </ol>
          ) : (
            <div className="empty">
              <h1>Ask a question, then break a provider</h1>
              <p>The relay finds another one, and the conversation carries on.</p>
              <ul>
                {SUGGESTIONS.map((s) => (
                  <li key={s}>
                    <button onClick={() => send(s)}>{s}</button>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <StylePicker
          value={chat.style}
          onChange={chat.setStyle}
          disabled={providers.length > 0 && providers.every((p) => p.fake)}
        />
        <Composer key={chat.id} busy={busy} onSend={send} onStop={chat.stop} />
      </section>

      <aside aria-label="Route">
        <div className="board">
          <Track compact providers={providers} listen={listen} />
          <Levers providers={providers} />
        </div>
        <label className="check">
          <input
            type="checkbox"
            checked={chat.useCache}
            onChange={(e) => chat.setUseCache(e.target.checked)}
          />
          Reuse answers to similar questions
        </label>
      </aside>
    </main>
  );
}

type StopProps = { message: Message; request?: RelayRequest; onRetry?: () => void };

function Stop({ message: m, request, onRetry }: StopProps) {
  if (m.role === "user")
    return (
      <li className="stop user">
        <span className="who">You</span>
        <p>{m.content}</p>
      </li>
    );
  return (
    <li className={`stop assistant ${m.state}`}>
      <span className="who">{m.provider || "Relay"}</span>
      {m.content ? (
        <div className="prose">
          <Markdown
            remarkPlugins={[remarkGfm]}
            // An image in an answer would make the browser call whatever address the model wrote.
            disallowedElements={["img"]}
            components={{
              a: ({ href, children }) => (
                <a href={href} target="_blank" rel="noreferrer">
                  {children}
                </a>
              ),
              pre: ({ children }) => {
                const code = (children as ReactElement<{ className?: string; children?: string }>)
                  .props;
                // Wait for the whole answer: half a diagram can't be drawn.
                if (code.className?.includes("language-mermaid") && m.state !== "streaming")
                  return <Diagram source={String(code.children)} />;
                return <pre>{children}</pre>;
              },
            }}
          >
            {m.content}
          </Markdown>
        </div>
      ) : (
        m.state === "streaming" && <p className="waiting">Finding a provider</p>
      )}
      {m.state === "failed" && <p className="problem">{m.error}</p>}
      <div className="foot">
        {m.state !== "failed" && <span>{describe(m, request)}</span>}
        {onRetry && m.state !== "streaming" && (
          <button className="link" onClick={onRetry}>
            {m.state === "done" ? "Ask again" : "Try again"}
          </button>
        )}
      </div>
    </li>
  );
}

function describe(m: Message, request?: RelayRequest): string {
  if (m.state === "streaming") return "";
  if (m.state === "stopped") return "Stopped.";
  const seconds = ((m.ms ?? 0) / 1000).toFixed(1);
  const from = m.provider === "cache" ? "Reused a saved answer" : `Answered by ${m.provider}`;
  const others = (request?.attempts ?? []).filter((a) => a.provider !== m.provider);
  const names = (skipped: boolean) => [
    ...new Set(
      others
        .filter((a) => (a.outcome === "skipped_circuit_open") === skipped)
        .map((a) => a.provider),
    ),
  ];
  const failed = names(false);
  const skipped = names(true).filter((n) => !failed.includes(n));
  return [
    `${from} in ${seconds} s.`,
    failed.length && `${failed.join(" and ")} failed first.`,
    skipped.length && `${skipped.join(" and ")} skipped, still down.`,
    m.cutShort && "Reached the length limit.",
  ]
    .filter(Boolean)
    .join(" ");
}

type StylePickerProps = { value: Style; onChange: (style: Style) => void; disabled: boolean };

function StylePicker({ value, onChange, disabled }: StylePickerProps) {
  return (
    <fieldset className="styles" disabled={disabled}>
      <legend>Answer style</legend>
      {(Object.keys(STYLES) as Style[]).map((s) => (
        <label key={s}>
          <input
            type="radio"
            name="style"
            checked={!disabled && value === s}
            onChange={() => onChange(s)}
          />
          {STYLES[s].label}
        </label>
      ))}
      {disabled && <p>Practice providers only have prepared answers.</p>}
    </fieldset>
  );
}

type ComposerProps = { busy: boolean; onSend: (text: string) => void; onStop: () => void };

function Composer({ busy, onSend, onStop }: ComposerProps) {
  const [text, setText] = useState("");
  const input = useRef<HTMLTextAreaElement>(null);

  function submit() {
    if (busy || !text.trim()) return;
    onSend(text.trim());
    setText("");
    input.current?.focus();
  }

  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        submit();
      }}
    >
      <textarea
        ref={input}
        aria-label="Message"
        placeholder="Type a message"
        rows={1}
        value={text}
        maxLength={20000}
        autoFocus
        onChange={(e) => setText(e.target.value)}
        onKeyDown={(e) => {
          // isComposing: Enter is confirming a word in an input method, not sending.
          if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            submit();
          }
        }}
      />
      {busy ? (
        <button type="button" onClick={onStop}>
          Stop
        </button>
      ) : (
        <button disabled={!text.trim()}>Send</button>
      )}
    </form>
  );
}
