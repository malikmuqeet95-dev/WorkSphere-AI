"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Empty, formatDate, Loading, Notice, styles } from "../../components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { errorMessage } from "../../lib/ws-session";
import { queryKeys } from "../../lib/ws-query-core";
import { createConversation, deleteConversation, getMessages, listConversations, renameConversation, sendMessage, formatCitationLocator, type ChatMode, type ChatMessage, type Conversation } from "./ws-chat";
import { consumeChatStream, StreamError } from "./ws-stream";
import extra from "../workspaces/ws-knowledge.module.css";

function MessageBubble({ message }: { message: ChatMessage }) {
  const sources = message.citations ?? [];
  const [downloadError, setDownloadError] = useState("");
  const {client} = useAuth();
  const download = async (id: string, filename: string) => {
    setDownloadError("");
    try {
      const blob = await client.request<Blob>(
        `/workspaces/${encodeURIComponent(message.workspace_id)}/documents/${encodeURIComponent(id)}/download`,
        { response: "blob" },
      );
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url; a.download = filename; a.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (e) { setDownloadError(errorMessage(e)); }
  };
  return (
    <article className={extra.message} data-role={message.role}>
      <div className={extra.messageHead}><strong>{message.role === "USER" ? "You" : "Assistant"}</strong><small>{formatDate(message.created_at)}</small></div>
      <p>{message.content}</p>
      {message.status !== "COMPLETED" && <small>{message.status === "FAILED" ? "Response failed. Send a new request to try again." : "Response in progress or interrupted. Refresh history."}</small>}
      {!!sources.length && <div className={extra.sources}><strong>Sources</strong><ul>{sources.map((source, index) => <li key={index}>
        <strong>[{source.source_label}]</strong>{" "}
        {source.is_valid ? <>{source.filename ?? "Document"} · {formatCitationLocator(source.source_locator)}
          {source.document_id && source.filename && <button type="button" className={styles.secondary} onClick={() => void download(source.document_id!, source.filename!)}>Download source</button>}
        </> : "Source no longer available"}
      </li>)}</ul>{downloadError && <Notice error>{downloadError}</Notice>}</div>}
    </article>
  );
}

function ConversationPanel({ wid, conversation, busy, setBusy, onRemove }: { wid: string; conversation: Conversation; busy: boolean; setBusy: (busy: boolean) => void; onRemove: () => void }) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  const cid = conversation.id;
  const cache = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [draft, setDraft] = useState("");
  const [mode, setMode] = useState<ChatMode>("knowledge");
  const [live, setLive] = useState("");
  const [question, setQuestion] = useState("");
  const [error, setError] = useState("");
  const [title, setTitle] = useState(conversation.title);
  const [renaming, setRenaming] = useState(false);
  const [confirm, setConfirm] = useState(false);
  const controller = useRef<AbortController | null>(null);
  const mounted = useRef(true);
  useEffect(() => {
    mounted.current = true;
    const unsub = client.subscribe(() => {
      if (client.getSnapshot().user?.id !== uid) controller.current?.abort();
    });
    return () => { mounted.current = false; controller.current?.abort(); unsub(); };
  }, [client, uid]);
  const messages = useQuery({
    queryKey: queryKeys.messages(uid, wid, cid, offset, 30),
    queryFn: ({ signal }) => getMessages(client, wid, cid, offset, 30, signal),
    enabled: !!uid,
    refetchOnWindowFocus: !busy,
  });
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
    setQuestion(content);
    setDraft("");
    setLive("");
    try {
      const stream = await sendMessage(client, wid, cid, content, crypto.randomUUID(), abort.signal, mode);
      await consumeChatStream(stream, (part) => {
        if (mounted.current && !abort.signal.aborted && client.getSnapshot().user?.id === uid)
          setLive((old) => old + part);
      }, abort.signal);
    } catch (err) {
      if (mounted.current) setError(abort.signal.aborted ? "Response stopped. Refresh history to check its final status." : err instanceof StreamError ? err.message : errorMessage(err));
    } finally {
      try {
        if (mounted.current && client.getSnapshot().user?.id === uid) {
          await invalidate();
          const page = await getMessages(client, wid, cid, 0, 30);
          if (mounted.current) setOffset(Math.max(0, Math.floor((page.total - 1) / 30) * 30));
        }
      } catch {
        if (mounted.current) setError("Could not refresh saved history. Use Refresh before sending again.");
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
    } catch (err) { if (mounted.current) setError(errorMessage(err)); }
    finally { setBusy(false); }
  };
  return <>
    <div className={styles.panelHead}>
      <h2>{conversation.title}</h2>
      <div className={extra.actions}>
        <button className={styles.secondary} disabled={busy} onClick={() => { setTitle(conversation.title); setRenaming(!renaming); }}>Rename</button>
        <button className={extra.danger} disabled={busy} onClick={() => setConfirm(!confirm)}>Delete</button>
        <button className={styles.secondary} disabled={busy} onClick={() => void messages.refetch()}>Refresh</button>
      </div>
    </div>
    {renaming && <form className={extra.composer} onSubmit={(e) => { e.preventDefault(); void modify(false); }}>
      <label htmlFor="conversation-title">Conversation title</label>
      <textarea id="conversation-title" rows={1} maxLength={200} value={title} onChange={(e) => setTitle(e.target.value)} />
      <button className={styles.primary} disabled={busy || !title.trim()}>Save title</button>
    </form>}
    {confirm && <div className={extra.confirm}><p>Delete this conversation and its messages?</p><div className={extra.actions}><button className={extra.danger} disabled={busy} onClick={() => void modify(true)}>Confirm delete</button><button className={styles.secondary} onClick={() => setConfirm(false)}>Cancel</button></div></div>}
    {error && <Notice error>{error}</Notice>}
    <div className={extra.chatBody}>
      {messages.isPending ? <Loading label="Loading messages…" /> : messages.isError ? <Notice error>{errorMessage(messages.error)}</Notice> :
        <div className={extra.messageList}>
          {!messages.data.items.length && !question && <Empty title="Start a conversation"><p>Ask a standalone question about your uploaded documents.</p></Empty>}
          {messages.data.items.map((message) => <MessageBubble key={message.id} message={message} />)}
          {question && <article className={extra.message} data-role="USER"><strong>You</strong><p>{question}</p></article>}
          {question && <article className={extra.message} data-role="ASSISTANT" aria-live="polite"><strong>Assistant · generating</strong><p>{live || "Waiting for response…"}</p></article>}
          {messages.data.total > 30 && <div className={styles.pagination}><span>{messages.data.total} messages</span><div><button className={styles.secondary} disabled={busy || !offset} onClick={() => setOffset(Math.max(0, offset - 30))}>Previous</button><button className={styles.secondary} disabled={busy || offset + 30 >= messages.data.total} onClick={() => setOffset(offset + 30)}>Next</button></div></div>}
        </div>}
    </div>
    <form className={extra.composer} onSubmit={(event) => { event.preventDefault(); void send(); }}>
      <label htmlFor="chat-mode">Answer mode</label>
      <select id="chat-mode" disabled={busy} value={mode} onChange={(e) => setMode(e.target.value === "general" ? "general" : "knowledge")}>
        <option value="knowledge">Workspace knowledge</option>
        <option value="general">General assistant</option>
      </select>
      <label htmlFor="chat-question">{mode === "knowledge" ? "Ask about your documents" : "Ask a general question"}</label>
      <textarea id="chat-question" rows={3} maxLength={2000} disabled={busy} value={draft} onChange={(e) => setDraft(e.target.value)} placeholder={mode === "knowledge" ? "Which day is team lunch?" : "Explain what a vector database is…"} />
      <div className={extra.composerFooter}><small>{draft.length}/2000 · {mode === "knowledge" ? "Use a standalone question. Selected passages may be sent to the configured provider." : "Do not include confidential information."}</small>
        {question ? <button type="button" className={styles.secondary} onClick={() => controller.current?.abort()}>Stop</button> : <button className={styles.primary} disabled={busy || !draft.trim() || !messages.data || messages.isError}>Send</button>}
      </div>
    </form>
  </>;
}

export function ChatWorkspace({ wid }: { wid: string }) {
  const { client, state } = useAuth();
  // Remount all local chat state when account or workspace changes.
  return <ChatScope key={`${state.user?.id ?? ""}:${wid}`} wid={wid} client={client} uid={state.user?.id ?? ""} />;
}

function ChatScope({ wid, uid, client }: { wid: string; uid: string; client: ReturnType<typeof useAuth>["client"] }) {
  const cache = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const history = useQuery({
    queryKey: queryKeys.conversations(uid, wid, offset, 20),
    queryFn: ({ signal }) => listConversations(client, wid, uid, offset, 20, signal),
    enabled: !!uid,
    refetchOnWindowFocus: !busy,
  });
  const conversation = history.data?.items.find((c) => c.id === selected);
  const create = async () => {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const row = await createConversation(client, wid);
      setOffset(0);
      setSelected(row.id);
      await cache.invalidateQueries({ queryKey: ["conversations", uid, wid] });
    } catch (err) { setError(errorMessage(err)); }
    finally { setBusy(false); }
  };
  return <div className={extra.chatGrid}>
    <aside className={styles.panel} aria-label="Conversation history">
      <div className={styles.panelHead}><h2>History</h2><button className={styles.secondary} disabled={busy || !uid} onClick={() => void create()}>+ New</button></div>
      {error && <Notice error>{error}</Notice>}
      {history.isPending ? <Loading label="Loading conversations…" /> : history.isError ? <><Notice error>{errorMessage(history.error)}</Notice><button className={styles.secondary} onClick={() => void history.refetch()}>Try again</button></> :
        <><ul className={extra.historyList}>{history.data.items.map((c) => <li key={c.id}><button disabled={busy} aria-pressed={selected === c.id} className={extra.historyItem} onClick={() => setSelected(c.id)}><strong>{c.title}</strong><small>{formatDate(c.updated_at)}</small></button></li>)}</ul>
          {!history.data.items.length && <p>No conversations yet.</p>}
          {history.data.total > 20 && <div className={styles.pagination}><span>{history.data.total} total</span><div><button className={styles.secondary} disabled={busy || !offset} onClick={() => { setOffset(Math.max(0, offset - 20)); setSelected(null); }}>Previous</button><button className={styles.secondary} disabled={busy || offset + 20 >= history.data.total} onClick={() => { setOffset(offset + 20); setSelected(null); }}>Next</button></div></div>}</>}
    </aside>
    <section className={`${styles.panel} ${extra.chatPanel}`}>
      <Notice>Workspace knowledge uses uploaded documents with source citations. If a cloud provider is configured, questions and selected passages may leave this machine. Use only files approved for that provider.</Notice>
      {conversation && !history.isError ? <ConversationPanel key={conversation.id} wid={wid} conversation={conversation} busy={busy} setBusy={setBusy} onRemove={() => setSelected(null)} /> :
        <div className={extra.chatBody}><div className={extra.welcome}><h2>Knowledge chat</h2><p>Create or select a conversation to ask about workspace documents.</p></div></div>}
    </section>
  </div>;
}
