"use client";

import { Rate } from "../product/feedback";
import { Export } from "../product/reports";
import { Preview } from "../product/preview";
import { useSearchParams } from "next/navigation";
import { createContext, useContext } from "react";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Select,
  Textarea,
  Icon,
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
  createConversation,
  deleteConversation,
  getMessages,
  listConversations,
  renameConversation,
  sendMessage,
  formatCitationLocator,
  type ChatMode,
  type ChatMessage,
  type Conversation,
} from "./ws-chat";
import { consumeChatStream, StreamError } from "./ws-stream";
import { Scope } from "../product/intelligence";
import { scopeBody } from "../product/selection";
import extra from "../workspaces/ws-knowledge.module.css";

const SourceContext = createContext<(value: string) => void>(() => {});
function MessageBubble({ message }: { message: ChatMessage }) {
  const inspect = useContext(SourceContext);
  const [copy, setCopy] = useState("Copy");
  const sources = message.citations ?? [];
  const [downloadError, setDownloadError] = useState("");
  const { client } = useAuth();
  const download = async (id: string, filename: string) => {
    setDownloadError("");
    try {
      const blob = await client.request<Blob>(
        `/workspaces/${encodeURIComponent(message.workspace_id)}/documents/${encodeURIComponent(id)}/download`,
        { response: "blob" },
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = filename;
      a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) {
      setDownloadError(errorMessage(e));
    }
  };
  return (
    <article className={extra.message} data-role={message.role}>
      <div className={extra.messageHead}>
        <strong>{message.role === "USER" ? "You" : "Assistant"}</strong>
        <small>{formatDate(message.created_at)}</small>
        <button
          className={styles.textLink}
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(message.content);
              setCopy("Copied");
            } catch {
              setCopy("Copy failed");
            }
          }}
        >
          {copy}
        </button>
      </div>
      <p>
        {message.role === "ASSISTANT"
          ? message.content.split(/(\[S\d+\])/g).map((part, i) =>
              i % 2 &&
              sources.some(
                (source) => source.is_valid && "[" + source.source_label + "]" === part,
              ) ? (
                <button
                  key={i}
                  type="button"
                  onClick={() => {
                    const id = sources.find(
                      (c) => "[" + c.source_label + "]" === part,
                    )?.document_id;
                    if (id) inspect(id);
                  }}
                >
                  <mark>{part}</mark>
                </button>
              ) : (
                part
              ),
            )
          : message.content}
      </p>
      {message.role === "ASSISTANT" &&
        /insufficient evidence|not enough evidence|could not find enough/i.test(
          message.content,
        ) && (
          <Notice>
            Insufficient evidence · Try a more specific question or add a source.
          </Notice>
        )}
      {message.status !== "COMPLETED" && (
        <small>
          {message.status === "FAILED"
            ? "Response failed. Send a new request to try again."
            : "Response in progress or interrupted. Refresh history."}
        </small>
      )}
      {message.role === "ASSISTANT" && message.status === "COMPLETED" && (
        <Export wid={message.workspace_id} item={message.id} kind="answer" />
      )}{" "}
      {message.knowledge && message.status === "COMPLETED" && (
        <Rate wid={message.workspace_id} mid={message.id} />
      )}{" "}
      {!!sources.length && (
        <div className={extra.sources}>
          <strong>Sources</strong>
          <ul>
            {sources.map((source, index) => (
              <li key={index}>
                <code>[{source.source_label}]</code>{" "}
                {source.is_valid ? (
                  <>
                    {source.filename ?? "Document"} ·{" "}
                    {formatCitationLocator(source.source_locator)}
                    {source.document_id && (
                      <button
                        className={styles.textLink}
                        onClick={() => inspect(source.document_id!)}
                      >
                        Preview
                      </button>
                    )}
                    {source.document_id && source.filename && (
                      <button
                        type="button"
                        className={styles.secondary}
                        onClick={() =>
                          void download(source.document_id!, source.filename!)
                        }
                      >
                        Download source
                      </button>
                    )}
                  </>
                ) : (
                  "Source no longer available"
                )}
              </li>
            ))}
          </ul>
          {downloadError && <Notice error>{downloadError}</Notice>}
        </div>
      )}
    </article>
  );
}

function ConversationPanel({
  wid,
  conversation,
  busy,
  setBusy,
  onRemove,
}: {
  wid: string;
  conversation: Conversation;
  busy: boolean;
  setBusy: (busy: boolean) => void;
  onRemove: () => void;
}) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  const cid = conversation.id;
  const cache = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [draft, setDraft] = useState("");
  const [ids, setIds] = useState<string[]>([]),
    [advanced, setAdvanced] = useState(false);
  const [mode, setMode] = useState<ChatMode>("knowledge");
  const [live, setLive] = useState("");
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [title, setTitle] = useState(conversation.title);
  const [renaming, setRenaming] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const followLatest = useRef(true);
  const scrollArea = useRef<HTMLDivElement>(null);
  const controller = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    const unsub = client.subscribe(() => {
      if (client.getSnapshot().user?.id !== uid) controller.current?.abort();
    });
    return () => {
      mounted.current = false;
      controller.current?.abort();
      unsub();
    };
  }, [client, uid]);
  const messages = useQuery({
    queryKey: queryKeys.messages(uid, wid, cid, offset, 30),
    queryFn: ({ signal }) => getMessages(client, wid, cid, offset, 30, signal),
    enabled: !!uid,
    refetchOnWindowFocus: !busy,
  });
  useEffect(() => {
    const area = scrollArea.current;
    if (area && followLatest.current && (question || messages.data))
      area.scrollTop = area.scrollHeight;
  }, [question, live, messages.data]);
  const invalidate = async () => {
    await Promise.all([
      cache.invalidateQueries({ queryKey: ["messages", uid, wid, cid] }),
      cache.invalidateQueries({ queryKey: ["conversations", uid, wid] }),
    ]);
  };
  const send = async () => {
    if (busy || controller.current || !draft.trim() || !messages.data) return;
    const abort = new AbortController();
    controller.current = abort;
    setBusy(true);
    setError("");
    const content = draft;
    followLatest.current = true;
    setQuestion(content);
    setDraft("");
    setLive("");
    try {
      const stream = await sendMessage(
        client,
        wid,
        cid,
        content,
        crypto.randomUUID(),
        abort.signal,
        mode,
        mode === "knowledge" ? scopeBody(ids, advanced) : {},
      );
      await consumeChatStream(
        stream,
        (part) => {
          if (
            mounted.current &&
            !abort.signal.aborted &&
            client.getSnapshot().user?.id === uid
          )
            setLive((old) => old + part);
        },
        abort.signal,
      );
    } catch (err) {
      if (mounted.current)
        setError(
          abort.signal.aborted
            ? "Response stopped. Refresh history to check its final status."
            : err instanceof StreamError
              ? err.message
              : errorMessage(err),
        );
    } finally {
      try {
        if (mounted.current && client.getSnapshot().user?.id === uid) {
          await invalidate();
          const page = await getMessages(client, wid, cid, 0, 30);
          if (mounted.current)
            setOffset(Math.max(0, Math.floor((page.total - 1) / 30) * 30));
        }
      } catch {
        if (mounted.current)
          setError(
            "Could not refresh saved history. Use Refresh before sending again.",
          );
      } finally {
        controller.current = null;
        if (mounted.current) {
          setLive("");
          setQuestion("");
          setBusy(false);
        }
      }
    }
  };
  const modify = async (remove: boolean) => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      if (remove) {
        await deleteConversation(client, wid, cid);
        cache.removeQueries({ queryKey: ["messages", uid, wid, cid] });
        onRemove();
      } else {
        await renameConversation(client, wid, cid, title.trim());
        setRenaming(false);
      }
      await cache.invalidateQueries({ queryKey: ["conversations", uid, wid] });
    } catch (err) {
      if (mounted.current) setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <div className={styles.panelHead}>
        <div>
          <h2>{conversation.title}</h2>
          <Export wid={wid} item={cid} kind="conversation" />
        </div>
        <div className={extra.actions}>
          <button
            className={styles.secondary}
            disabled={busy}
            onClick={() => {
              setTitle(conversation.title);
              setRenaming(!renaming);
            }}
          >
            Rename
          </button>
          <button
            className={extra.danger}
            disabled={busy}
            onClick={() => setConfirm(!confirm)}
          >
            Delete
          </button>
          <button
            className={styles.secondary}
            disabled={busy}
            onClick={() => void messages.refetch()}
          >
            Refresh
          </button>
        </div>
      </div>
      {renaming && (
        <form
          className={extra.composer}
          onSubmit={(e) => {
            e.preventDefault();
            void modify(false);
          }}
        >
          <label htmlFor="conversation-title">Conversation title</label>
          <Textarea
            id="conversation-title"
            rows={1}
            maxLength={200}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
          />
          <button className={styles.primary} disabled={busy || !title.trim()}>
            Save title
          </button>
        </form>
      )}
      {confirm && (
        <div className={extra.confirm}>
          <p>Delete this conversation and its messages?</p>
          <div className={extra.actions}>
            <button
              className={extra.danger}
              disabled={busy}
              onClick={() => void modify(true)}
            >
              Confirm delete
            </button>
            <button className={styles.secondary} onClick={() => setConfirm(false)}>
              Cancel
            </button>
          </div>
        </div>
      )}
      {error && <Notice error>{error}</Notice>}
      <div
        ref={scrollArea}
        onScroll={(event) => {
          const area = event.currentTarget;
          followLatest.current =
            area.scrollHeight - area.scrollTop - area.clientHeight < 60;
        }}
        className={extra.chatBody}
      >
        {messages.isPending ? (
          <Loading label="Loading messages…" />
        ) : messages.isError ? (
          <Notice error>{errorMessage(messages.error)}</Notice>
        ) : (
          <div className={extra.messageList}>
            {!messages.data.items.length && !question && (
              <Empty title="Start a conversation">
                <p>Ask a standalone question about your uploaded documents.</p>
              </Empty>
            )}
            {messages.data.items.map((message) => (
              <MessageBubble key={message.id} message={message} />
            ))}
            {question && (
              <article className={extra.message} data-role="USER">
                <strong>You</strong>
                <p>{question}</p>
              </article>
            )}
            {question && (
              <article
                className={extra.message}
                data-role="ASSISTANT"
                aria-live="polite"
              >
                <strong>Assistant · generating</strong>
                <p>{live || "Waiting for response…"}</p>
              </article>
            )}
            {messages.data.total > 30 && (
              <div className={styles.pagination}>
                <span>{messages.data.total} messages</span>
                <div>
                  <button
                    className={styles.secondary}
                    disabled={busy || !offset}
                    onClick={() => setOffset(Math.max(0, offset - 30))}
                  >
                    Previous
                  </button>
                  <button
                    className={styles.secondary}
                    disabled={busy || offset + 30 >= messages.data.total}
                    onClick={() => setOffset(offset + 30)}
                  >
                    Next
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
      <form
        className={extra.composer}
        onSubmit={(event) => {
          event.preventDefault();
          void send();
        }}
      >
        {mode === "knowledge" && (
          <Scope {...{ wid, ids, setIds, advanced, setAdvanced, disabled: busy }} />
        )}
        <label htmlFor="chat-mode">Answer mode</label>
        <Select
          id="chat-mode"
          disabled={busy}
          value={mode}
          onChange={(e) =>
            setMode(e.target.value === "general" ? "general" : "knowledge")
          }
        >
          <option value="knowledge">Workspace knowledge</option>
          <option value="general">General assistant</option>
        </Select>
        {mode === "knowledge" &&
          !draft &&
          messages.data?.items.some((m) => m.citations?.length) && (
            <button
              type="button"
              className={styles.textLink}
              onClick={() => setDraft("Which documents describe the approval process?")}
            >
              Ask about approval requirements
            </button>
          )}
        <label htmlFor="chat-question">
          {mode === "knowledge" ? "Ask about your documents" : "Ask a general question"}
        </label>
        <Textarea
          id="chat-question"
          rows={2}
          maxLength={2000}
          disabled={busy}
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          placeholder={
            mode === "knowledge"
              ? "Which day is team lunch?"
              : "Explain what a vector database is…"
          }
        />
        <div className={extra.composerFooter}>
          <small>
            {draft.length}/2000 ·{" "}
            {mode === "knowledge"
              ? "Use a standalone question. Selected passages may be sent to the configured provider."
              : "Do not include confidential information."}
          </small>
          {question ? (
            <button
              type="button"
              className={styles.secondary}
              onClick={() => controller.current?.abort()}
            >
              Stop
            </button>
          ) : (
            <button
              className={styles.primary}
              disabled={busy || !draft.trim() || !messages.data || messages.isError}
            >
              Send
              <Icon name="arrow" size={16} />
            </button>
          )}
        </div>
      </form>
    </>
  );
}

export function ChatWorkspace({ wid }: { wid: string }) {
  const { client, state } = useAuth();
  // Remount all local chat state when account or workspace changes.
  return (
    <ChatScope
      key={`${state.user?.id ?? ""}:${wid}`}
      wid={wid}
      client={client}
      uid={state.user?.id ?? ""}
    />
  );
}

function ChatScope({
  wid,
  uid,
  client,
}: {
  wid: string;
  uid: string;
  client: ReturnType<typeof useAuth>["client"];
}) {
  const cache = useQueryClient();
  const [offset, setOffset] = useState(0);
  const params = useSearchParams();
  const [filter, filterBy] = useState("");
  const [source, inspect] = useState("");
  const [selected, setSelected] = useState<string | null>(params.get("item"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const history = useQuery({
    queryKey: queryKeys.conversations(uid, wid, offset, 20),
    queryFn: ({ signal }) => listConversations(client, wid, uid, offset, 20, signal),
    enabled: !!uid,
    refetchOnWindowFocus: !busy,
  });
  const visible = history.data?.items.find((c) => c.id === selected);
  const direct = useQuery({
    queryKey: ["conversation", uid, wid, selected],
    enabled: !!selected && !visible && !history.isPending && !history.isError,
    queryFn: ({ signal }) =>
      client.request<Conversation>(
        "/workspaces/" +
          encodeURIComponent(wid) +
          "/conversations/" +
          encodeURIComponent(selected!),
        { signal },
      ),
  });
  const conversation =
    visible ??
    (!direct.isError && direct.data?.workspace_id === wid && direct.data.user_id === uid
      ? direct.data
      : undefined);
  const create = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const row = await createConversation(client, wid);
      setOffset(0);
      inspect("");
      setSelected(row.id);
      await cache.invalidateQueries({ queryKey: ["conversations", uid, wid] });
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <SourceContext.Provider value={inspect}>
      <div className={extra.chatGrid}>
        <aside
          className={`${styles.panel} ${extra.rail}`}
          aria-label="Conversation history"
        >
          <div className={styles.panelHead}>
            <h2>History</h2>
            <button
              className={styles.secondary}
              disabled={busy || !uid}
              onClick={() => void create()}
            >
              + New
            </button>
          </div>
          {error && <Notice error>{error}</Notice>}
          {history.isPending ? (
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
            <>
              <input
                aria-label="Search conversations"
                className={styles.control}
                placeholder="Search this page"
                value={filter}
                onChange={(e) => filterBy(e.target.value)}
              />
              <ul className={extra.historyList}>
                {history.data.items
                  .filter((c) => c.title.toLowerCase().includes(filter.toLowerCase()))
                  .map((c, i, items) => (
                    <li key={c.id}>
                      {(!i ||
                        formatDate(items[i - 1].updated_at) !==
                          formatDate(c.updated_at)) && (
                        <small>{formatDate(c.updated_at)}</small>
                      )}
                      <button
                        disabled={busy}
                        aria-pressed={selected === c.id}
                        className={extra.historyItem}
                        onClick={() => {
                          inspect("");
                          setSelected(c.id);
                        }}
                      >
                        <Icon name="chat" size={16} />
                        <strong title={c.title}>{c.title}</strong>
                      </button>
                    </li>
                  ))}
              </ul>
              {!history.data.items.length && <p>No conversations yet.</p>}
              {history.data.total > 20 && (
                <div className={styles.pagination}>
                  <span>{history.data.total} total</span>
                  <div>
                    <button
                      className={styles.secondary}
                      disabled={busy || !offset}
                      onClick={() => {
                        setOffset(Math.max(0, offset - 20));
                        setSelected(null);
                      }}
                    >
                      Previous
                    </button>
                    <button
                      className={styles.secondary}
                      disabled={busy || offset + 20 >= history.data.total}
                      onClick={() => {
                        setOffset(offset + 20);
                        setSelected(null);
                      }}
                    >
                      Next
                    </button>
                  </div>
                </div>
              )}
            </>
          )}
        </aside>
        <section className={`${styles.panel} ${extra.chatPanel}`}>
          <Notice>
            Workspace knowledge uses uploaded documents with source citations. If a
            cloud provider is configured, questions and selected passages may leave this
            machine. Use only files approved for that provider.
          </Notice>
          {conversation && !history.isError ? (
            <ConversationPanel
              key={conversation.id}
              wid={wid}
              conversation={conversation}
              busy={busy}
              setBusy={setBusy}
              onRemove={() => {
                inspect("");
                setSelected(null);
              }}
            />
          ) : (
            <div className={extra.chatBody}>
              <Empty title="Knowledge chat">
                <p>Create or select a conversation to ask about workspace documents.</p>
              </Empty>
            </div>
          )}
        </section>
        <aside className={styles.panel + " " + extra.sourcesPanel}>
          <h2>Source details</h2>
          {source && conversation ? (
            <>
              <Preview
                key={source}
                path={"/workspaces/" + wid + "/documents/" + source}
              />
              <a
                className={styles.textLink}
                href={"/workspaces/" + wid + "/documents?item=" + source}
              >
                Open cited document
              </a>
            </>
          ) : (
            <p>Select Preview beside a citation to inspect its source.</p>
          )}
        </aside>
      </div>
    </SourceContext.Provider>
  );
}
