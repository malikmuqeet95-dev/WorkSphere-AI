"use client";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Empty,
  formatDate,
  Loading,
  Notice,
  styles,
} from "../../components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { errorMessage } from "../../lib/ws-session";
import { queryKeys } from "../../lib/ws-query-core";
import {
  getMessages,
  listConversations,
  validCitations,
  type ChatMessage,
} from "./ws-chat";
import extra from "../workspaces/ws-knowledge.module.css";

// Off until Phase 9's actual read endpoints and schemas pass integration checks.
const HISTORY_ENABLED =
  process.env.NEXT_PUBLIC_WORKSPHERE_CHAT_HISTORY_ENABLED === "true";

function MessageBubble({ message }: { message: ChatMessage }) {
  const sources = validCitations(message);
  return (
    <article className={extra.message} data-role={message.role}>
      <div className={extra.messageHead}>
        <strong>{message.role === "USER" ? "You" : "Assistant"}</strong>
        <small>{formatDate(message.created_at)}</small>
      </div>
      <p>
        {message.content ||
          (message.status === "STREAMING" ? "Response incomplete." : "")}
      </p>
      {message.status !== "COMPLETED" && (
        <small>
          {message.status === "FAILED"
            ? "Response failed."
            : "Response is incomplete."}
        </small>
      )}
      {!!sources.length && (
        <div className={extra.sources}>
          <strong>Sources</strong>
          <ul>
            {sources.map((source, index) => (
              <li key={index}>{source.source_label}</li>
            ))}
          </ul>
        </div>
      )}
    </article>
  );
}

function HistoryMessages({ wid, cid }: { wid: string; cid: string }) {
  const { client, state } = useAuth();
  const [offset, setOffset] = useState(0);
  const limit = 30;
  const query = useQuery({
    queryKey: queryKeys.messages(state.user?.id ?? "", wid, cid, offset, limit),
    queryFn: ({ signal }) =>
      getMessages(client, wid, cid, offset, limit, signal),
    enabled: HISTORY_ENABLED,
  });
  if (query.isPending) return <Loading label="Loading message history…" />;
  if (query.isError)
    return (
      <>
        <Notice error>{errorMessage(query.error)}</Notice>
        <button
          className={styles.secondary}
          onClick={() => void query.refetch()}
        >
          Try again
        </button>
      </>
    );
  return (
    <div className={extra.stack}>
      {!query.data.items.length ? (
        <Empty title="No messages yet">
          <p>This conversation has no messages on this page.</p>
        </Empty>
      ) : (
        <div className={extra.messageList}>
          {query.data.items.map((message) => (
            <MessageBubble key={message.id} message={message} />
          ))}
        </div>
      )}
      {query.data.total > 0 && (
        <div className={styles.pagination}>
          <span>{query.data.total} messages</span>
          <div>
            <button
              className={styles.secondary}
              disabled={!offset}
              onClick={() => setOffset(Math.max(0, offset - limit))}
            >
              Previous
            </button>
            <button
              className={styles.secondary}
              disabled={offset + limit >= query.data.total}
              onClick={() => setOffset(offset + limit)}
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

export function ChatWorkspace({ wid }: { wid: string }) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const limit = 20;
  const history = useQuery({
    queryKey: queryKeys.conversations(uid, wid, offset, limit),
    queryFn: ({ signal }) =>
      listConversations(client, wid, uid, offset, limit, signal),
    enabled: HISTORY_ENABLED && !!uid,
  });
  const conversation =
    HISTORY_ENABLED && !history.isError
      ? history.data?.items.find((c) => c.id === selected)
      : undefined;
  return (
    <div className={extra.chatGrid}>
      <aside className={styles.panel} aria-label="Conversation history">
        <div className={styles.panelHead}>
          <h2>History</h2>
          <button className={styles.secondary} disabled>
            + New
          </button>
        </div>
        {!HISTORY_ENABLED ? (
          <div className={extra.disabledState}>
            <h3>History not connected</h3>
            <p>
              Saved conversations will be available after the chat backend is
              implemented.
            </p>
          </div>
        ) : history.isPending ? (
          <Loading label="Loading conversations…" />
        ) : history.isError ? (
          <>
            <Notice error>{errorMessage(history.error)}</Notice>
            <button
              className={styles.secondary}
              onClick={() => void history.refetch()}
            >
              Try again
            </button>
          </>
        ) : (
          <div className={extra.stack}>
            {!history.data?.items.length ? (
              <p>No conversations on this page.</p>
            ) : (
              <ul className={extra.historyList}>
                {history.data.items.map((c) => (
                  <li key={c.id}>
                    <button
                      aria-pressed={selected === c.id}
                      className={extra.historyItem}
                      onClick={() => {
                        setSelected(c.id);
                        setDraft("");
                      }}
                    >
                      <strong>{c.title}</strong>
                      <small>{formatDate(c.updated_at)}</small>
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {history.data && history.data.total > 0 && (
              <div className={styles.pagination}>
                <span>{history.data.total} total</span>
                <div>
                  <button
                    className={styles.secondary}
                    disabled={!offset}
                    onClick={() => {
                      setOffset(Math.max(0, offset - limit));
                      setSelected(null);
                      setDraft("");
                    }}
                  >
                    Previous
                  </button>
                  <button
                    className={styles.secondary}
                    disabled={offset + limit >= history.data.total}
                    onClick={() => {
                      setOffset(offset + limit);
                      setSelected(null);
                      setDraft("");
                    }}
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </aside>
      <section className={`${styles.panel} ${extra.chatPanel}`}>
        <div className={styles.panelHead}>
          <div>
            <h2>{conversation?.title ?? "Knowledge assistant"}</h2>
            <p>Ask questions about the documents in this workspace.</p>
          </div>
          <span className={extra.status}>Not connected</span>
        </div>
        <div className={extra.chatBody}>
          {conversation ? (
            <HistoryMessages
              key={conversation.id}
              wid={wid}
              cid={conversation.id}
            />
          ) : (
            <div className={extra.welcome}>
              <span className={extra.featureIcon} aria-hidden="true">
                ◫
              </span>
              <h2>Knowledge chat</h2>
              <p>
                {HISTORY_ENABLED
                  ? "Select a saved conversation to inspect its message history."
                  : "Question answering and saved conversations will become available once the RAG pipeline is connected."}
              </p>
            </div>
          )}
        </div>
        <div className={extra.composer}>
          <label htmlFor="chat-draft">Draft a question (optional)</label>
          <textarea
            id="chat-draft"
            rows={3}
            maxLength={4000}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            placeholder="What would you like to know about this workspace?"
          />
          <div className={extra.composerFooter}>
            <small>
              Local draft only. Not sent or saved. AI generation arrives in
              Phase 9.
            </small>
            <button className={styles.primary} disabled>
              Send
            </button>
          </div>
        </div>
      </section>
    </div>
  );
}
