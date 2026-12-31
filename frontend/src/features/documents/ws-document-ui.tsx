"use client";
import { Inspector } from "../product/preview";
import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Badge,
  Icon,
  Empty,
  formatDate,
  Loading,
  Notice,
  styles,
} from "../../components/ui/ws-ui";
import { useAuth } from "../auth/ws-auth-provider";
import { useWorkspaceAdmin } from "../workspaces/ws-workspace-query";
import { errorMessage } from "../../lib/ws-session";
import { invalidateDocuments, queryKeys } from "../../lib/ws-query-core";
import {
  availableIntents,
  documentIntent,
  uploadDocument,
  downloadDocument,
  type DocumentQueued,
  documentStatus,
  fileSize,
  getDocument,
  getJob,
  processingActive,
  listDocuments,
  type DocumentIntent,
  type DocumentRecord,
} from "./ws-documents";
import extra from "../workspaces/ws-knowledge.module.css";

function Status({ value }: { value: string }) {
  return <Badge status={value}>{documentStatus(value)}</Badge>;
}

function DocumentDetails({
  wid,
  did,
  close,
  admin,
}: {
  wid: string;
  did: string;
  close: () => void;
  admin: boolean;
}) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  const cache = useQueryClient();
  const [confirm, setConfirm] = useState<DocumentIntent | null>(null);
  const [message, setMessage] = useState("");
  const [failure, setFailure] = useState("");
  const [latestJob, setLatestJob] = useState<string | null>(null);
  const detail = useQuery({
    queryKey: queryKeys.document(uid, wid, did),
    queryFn: ({ signal }) => getDocument(client, wid, did, signal),
    refetchInterval: (query) =>
      query.state.data && processingActive(query.state.data.status) ? 2000 : false,
  });
  const change = useMutation({
    mutationFn: (intent: DocumentIntent) => documentIntent(client, wid, did, intent),
    onSuccess: () => invalidateDocuments(cache, uid, wid),
  });
  async function apply(intent: DocumentIntent) {
    if (
      !detail.data ||
      detail.isError ||
      change.isPending ||
      !availableIntents(detail.data.status, admin).includes(intent)
    )
      return;
    setFailure("");
    setMessage("");
    try {
      const result = await change.mutateAsync(intent);
      if ("job_id" in result) setLatestJob(result.job_id);
      setConfirm(null);
      setMessage(
        intent === "delete"
          ? "Deletion requested. Physical cleanup is handled by the ingestion service."
          : "Retry requested. Ingestion processing will handle the queued job.",
      );
    } catch (error) {
      setFailure(errorMessage(error));
      setConfirm(null);
    }
  }
  const doc = detail.isError ? undefined : detail.data;
  const download = useMutation({
    mutationFn: () => downloadDocument(client, wid, did),
    onSuccess: (blob) => {
      if (!doc) return;
      const url = URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = doc.filename;
      anchor.click();
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    },
    onError: (error) => setFailure(errorMessage(error)),
  });
  return (
    <section className={styles.panel} aria-labelledby="doc-detail-heading">
      <div className={styles.panelHead}>
        <h2 id="doc-detail-heading">Document details</h2>
        <button className={styles.secondary} onClick={close}>
          Close
        </button>
      </div>
      {detail.isPending ? (
        <Loading label="Loading document…" />
      ) : detail.isError ? (
        <>
          <Notice error>{errorMessage(detail.error)}</Notice>
          <button className={styles.secondary} onClick={() => void detail.refetch()}>
            Try again
          </button>
        </>
      ) : doc ? (
        <div className={extra.stack}>
          <div className={extra.docTitle}>
            <strong>{doc.filename}</strong>
            <Status value={doc.status} />
          </div>
          <dl className={styles.detail}>
            <div>
              <dt>File size</dt>
              <dd>{fileSize(doc.size_bytes)}</dd>
            </div>
            <div>
              <dt>File type</dt>
              <dd>{doc.mime_type}</dd>
            </div>
            <div>
              <dt>Created</dt>
              <dd>{formatDate(doc.created_at)}</dd>
            </div>
            <div>
              <dt>Updated</dt>
              <dd>{formatDate(doc.updated_at)}</dd>
            </div>
          </dl>
          <Inspector wid={wid} did={did} admin={admin} />
          {latestJob && <JobProgress wid={wid} jid={latestJob} />}
          {message && <Notice>{message}</Notice>}
          {failure && <Notice error>{failure}</Notice>}
          <div className={extra.actions}>
            <button
              disabled={download.isPending || doc.status === "DELETING"}
              className={styles.secondary}
              onClick={() => {
                setFailure("");
                download.mutate();
              }}
            >
              Download
            </button>
            {availableIntents(doc.status, admin).map((intent) => (
              <button
                key={intent}
                disabled={change.isPending || detail.isFetching}
                className={intent === "delete" ? extra.danger : styles.secondary}
                onClick={() => {
                  setConfirm(intent);
                  setFailure("");
                  setMessage("");
                }}
              >
                {intent === "delete" ? "Request deletion" : "Request retry"}
              </button>
            ))}
          </div>
          {confirm && availableIntents(doc.status, admin).includes(confirm) && (
            <div
              className={extra.confirm}
              role="group"
              aria-label="Confirm document operation"
            >
              <p>
                {confirm === "delete"
                  ? "Request deletion of this document and all versions? The backend will mark it for cleanup."
                  : "Queue another ingestion attempt for this failed document?"}
              </p>
              <div className={extra.actions}>
                <button
                  className={styles.secondary}
                  disabled={change.isPending}
                  onClick={() => setConfirm(null)}
                >
                  Cancel
                </button>
                <button
                  className={confirm === "delete" ? extra.danger : styles.primary}
                  disabled={change.isPending || detail.isFetching}
                  onClick={() => void apply(confirm)}
                >
                  {change.isPending ? "Submitting…" : "Confirm request"}
                </button>
              </div>
            </div>
          )}
        </div>
      ) : null}
    </section>
  );
}

function JobProgress({ wid, jid }: { wid: string; jid: string }) {
  const { client, state } = useAuth();
  const job = useQuery({
    queryKey: ["phase7-job", state.user?.id, wid, jid],
    queryFn: ({ signal }) => getJob(client, wid, jid, signal),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      return status === "SUCCEEDED" || status === "FAILED" || query.state.error
        ? false
        : 2000;
    },
  });
  if (job.isError)
    return (
      <Notice>Job status unavailable. Refresh documents for current state.</Notice>
    );
  if (job.isPending) return <Loading label="Loading ingestion status…" />;
  return (
    <Notice>
      Job: {job.data.status} · Attempts: {job.data.attempt_count}
      {job.data.error_code ? ` · ${job.data.error_code}` : ""}
    </Notice>
  );
}

function DocumentRows({
  records,
  select,
}: {
  records: DocumentRecord[];
  select: (id: string) => void;
}) {
  return (
    <ul className={extra.documentList}>
      {records.map((doc) => (
        <li key={doc.id}>
          <button className={extra.documentRow} onClick={() => select(doc.id)}>
            <span
              className={extra.fileIcon}
              data-ext={doc.filename.split(".").pop()?.toLowerCase()}
              aria-hidden="true"
            >
              <Icon name="file" />
            </span>
            <span className={extra.fileLabel}>
              <strong>{doc.filename}</strong>
              <small>
                {fileSize(doc.size_bytes)} · {formatDate(doc.updated_at)}
              </small>
            </span>
            <Status value={doc.status} />
            <span aria-hidden="true">›</span>
          </button>
        </li>
      ))}
    </ul>
  );
}

export function DocumentManager({ wid }: { wid: string }) {
  const { client, state } = useAuth();
  const uid = state.user?.id ?? "";
  const [offset, setOffset] = useState(0);
  const params = useSearchParams();
  const [selected, setSelected] = useState<string | null>(params.get("item"));
  const [filter, filterBy] = useState(""),
    [sort, order] = useState("updated_at");
  const limit = 20;
  const cache = useQueryClient();
  const [file, setFile] = useState<File | null>(null);
  const [receipt, setReceipt] = useState<DocumentQueued | null>(null);
  const [uploadError, setUploadError] = useState("");
  const [dragging, setDragging] = useState(false);
  const [pickerKey, setPickerKey] = useState(0);
  const upload = useMutation({
    mutationFn: (selected: File) => uploadDocument(client, wid, selected),
    onSuccess: (result) => {
      setReceipt(result);
      setFile(null);
      setPickerKey((value) => value + 1);
      setOffset(0);
      void invalidateDocuments(cache, uid, wid);
    },
    onError: (error) => setUploadError(errorMessage(error)),
  });
  const documents = useQuery({
    queryKey: queryKeys.documentList(uid, wid, offset, limit),
    queryFn: ({ signal }) => listDocuments(client, wid, offset, limit, signal),
    refetchInterval: (query) =>
      query.state.data?.items.some((item) => processingActive(item.status))
        ? 2000
        : false,
  });
  const permissions = useWorkspaceAdmin(wid, true);
  const admin = permissions.isSuccess && !permissions.isFetching && permissions.data;
  const page = documents.isError ? undefined : documents.data;
  return (
    <div className={extra.stack}>
      <section className={styles.panel}>
        <div className={styles.panelHead}>
          <div>
            <h2>Knowledge files</h2>
            <p>
              {page
                ? `${page.total} ${page.total === 1 ? "document" : "documents"} in this workspace`
                : "Manage document metadata and processing status."}
            </p>
          </div>
          <div className={extra.actions}>
            <button
              className={styles.secondary}
              disabled={documents.isFetching}
              onClick={() => {
                void documents.refetch();
                void permissions.refetch();
              }}
            >
              Refresh
            </button>
          </div>
        </div>
        {admin && (
          <form
            className={extra.upload}
            onSubmit={(event) => {
              event.preventDefault();
              if (!file || upload.isPending) return;
              setUploadError("");
              setReceipt(null);
              if (file.size === 0 || file.size > 20 * 1024 * 1024) {
                setUploadError("Choose a non-empty file of at most 20 MiB.");
                return;
              }
              upload.mutate(file);
            }}
          >
            <div className={extra.drop} data-active={dragging}>
              <label className="sr-only" htmlFor="ws-upload">
                Choose a PDF, DOCX, TXT, CSV, XLSX, PNG or JPEG (max 20 MiB)
              </label>
              <Icon name={file ? "file" : "upload"} size={24} />
              <div aria-live="polite">
                {file ? (
                  <strong className={extra.selected}>
                    {file.name} · {fileSize(file.size)}
                  </strong>
                ) : (
                  <strong>
                    Drop a file here or <span>browse</span>
                  </strong>
                )}
                <div className={extra.types}>
                  {["PDF", "DOCX", "TXT", "CSV", "XLSX", "PNG", "JPEG"].map((t) => (
                    <code key={t}>{t}</code>
                  ))}{" "}
                  Up to 20 MiB
                </div>
              </div>
              <input
                onDragEnter={() => setDragging(true)}
                onDragLeave={() => setDragging(false)}
                onDrop={() => setDragging(false)}
                key={pickerKey}
                id="ws-upload"
                type="file"
                accept=".pdf,.docx,.txt,.csv,.xlsx,.png,.jpeg,.jpg"
                disabled={upload.isPending}
                onChange={(event) => {
                  setUploadError("");
                  setFile(event.target.files?.[0] ?? null);
                }}
              />
            </div>
            <button
              type="submit"
              className={styles.primary}
              disabled={!file || upload.isPending}
            >
              {upload.isPending ? "Uploading…" : "Upload document"}
            </button>
          </form>
        )}
        {uploadError && <Notice error>{uploadError}</Notice>}
        {receipt && (
          <Notice>
            Uploaded {receipt.filename}. Job ID: <code>{receipt.job_id}</code>
          </Notice>
        )}
        {receipt && <JobProgress wid={wid} jid={receipt.job_id} />}
        <Notice>
          Documents are processed in the background. Ready means text chunks and vectors
          were successfully indexed.
        </Notice>
        {permissions.isError && (
          <Notice error>
            Document management permissions could not be verified. Actions are disabled.
          </Notice>
        )}
        {documents.isPending ? (
          <Loading label="Loading documents…" />
        ) : documents.isError ? (
          <div className={extra.stack}>
            <Notice error>{errorMessage(documents.error)}</Notice>
            <button
              className={styles.secondary}
              onClick={() => void documents.refetch()}
            >
              Try again
            </button>
          </div>
        ) : page?.items.length ? (
          <>
            <div className="productActions">
              <input
                type="search"
                aria-label="Filter documents"
                placeholder="Filter this page by file or status"
                className={styles.control}
                value={filter}
                onChange={(e) => filterBy(e.target.value)}
              />
              <select
                aria-label="Sort documents"
                onChange={(e) => order(e.target.value)}
              >
                <option value="updated_at">Latest updates</option>
                <option value="filename">Name</option>
                <option value="status">Status</option>
              </select>
            </div>
            <DocumentRows
              records={page.items
                .filter((d) =>
                  (d.filename + " " + d.status)
                    .toLowerCase()
                    .includes(filter.toLowerCase()),
                )
                .sort((a, b) =>
                  sort === "filename"
                    ? a.filename.localeCompare(b.filename)
                    : sort === "status"
                      ? a.status.localeCompare(b.status)
                      : b.updated_at.localeCompare(a.updated_at),
                )}
              select={setSelected}
            />
          </>
        ) : (
          <Empty title={page?.total ? "No documents on this page" : "No documents yet"}>
            <p>
              {page?.total
                ? "Return to the first page."
                : "Uploaded documents will appear here."}
            </p>
          </Empty>
        )}
        {page && page.total > 0 && (
          <div className={styles.pagination}>
            <span>
              {page.items.length
                ? `${offset + 1}–${offset + page.items.length} of ${page.total}`
                : `0 of ${page.total} on this page`}
            </span>
            <div>
              <button
                className={styles.secondary}
                disabled={offset === 0}
                onClick={() => {
                  setOffset(Math.max(0, offset - limit));
                  setSelected(null);
                }}
              >
                Previous
              </button>
              <button
                className={styles.secondary}
                disabled={offset + limit >= page.total}
                onClick={() => {
                  setOffset(offset + limit);
                  setSelected(null);
                }}
              >
                Next
              </button>
            </div>
          </div>
        )}
      </section>
      {selected && !documents.isError && (
        <DocumentDetails
          key={selected}
          wid={wid}
          did={selected}
          close={() => setSelected(null)}
          admin={Boolean(admin)}
        />
      )}
    </div>
  );
}
