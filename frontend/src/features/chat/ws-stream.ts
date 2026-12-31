/** Parse authenticated POST SSE. Never replay a partially consumed response. */
export class StreamError extends Error {
  constructor() {
    super("Response incomplete. Refresh history before sending another question.");
  }
}

export async function consumeChatStream(
  stream: ReadableStream<Uint8Array>,
  onDelta: (text: string) => void,
  signal?: AbortSignal,
): Promise<void> {
  const reader = stream.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let buffer = "";
  let started = false;
  let done = false;
  let answerLength = 0;
  let receivedCitations = false;
  let received = 0;
  const cancel = () => {
    void reader.cancel().catch(() => {});
  };
  signal?.addEventListener("abort", cancel, { once: true });
  const frame = (raw: string) => {
    let event = "";
    const data: string[] = [];
    for (const line of raw.split(/\r?\n/)) {
      if (line.startsWith(":")) continue;
      if (line.startsWith("event:")) event = line.slice(6).trim();
      if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (!event && !data.length) return;
    const parsed: unknown = JSON.parse(data.join("\n"));
    if (!parsed || typeof parsed !== "object" || done) throw new StreamError();
    const value = parsed as Record<string, unknown>;
    if (event === "start" && !started && typeof value.message_id === "string") {
      started = true;
    } else if (
      event === "delta" &&
      started &&
      !receivedCitations &&
      typeof value.text === "string"
    ) {
      answerLength += value.text.length;
      if (answerLength > 32000 || value.text.includes("\0")) throw new StreamError();
      onDelta(value.text);
    } else if (
      event === "citations" &&
      started &&
      !receivedCitations &&
      answerLength > 0 &&
      Array.isArray(value.sources) &&
      value.sources.length <= 5 &&
      value.sources.every((c: unknown) => {
        if (!c || typeof c !== "object") return false;
        const s = c as Record<string, unknown>;
        return (
          typeof s.source_label === "string" &&
          /^S[1-5]$/.test(s.source_label) &&
          typeof s.citation_index === "number" &&
          s.citation_index === Number(s.source_label.slice(1)) - 1 &&
          !!s.source_locator &&
          typeof s.source_locator === "object" &&
          !Array.isArray(s.source_locator) &&
          (s.is_valid === true
            ? typeof s.document_id === "string" &&
              /^[0-9a-f-]{36}$/i.test(s.document_id) &&
              typeof s.filename === "string"
            : s.is_valid === false && s.document_id === null && s.filename === null)
        );
      }) &&
      new Set(value.sources.map((s) => s.source_label)).size === value.sources.length
    ) {
      receivedCitations = true;
    } else if (
      event === "done" &&
      started &&
      answerLength > 0 &&
      value.status === "COMPLETED"
    ) {
      done = true;
    } else {
      throw new StreamError();
    }
  };
  try {
    while (!done) {
      if (signal?.aborted) throw new StreamError();
      const result = await reader.read();
      if (result.done) break;
      received += result.value.byteLength;
      if (received > 2 * 1024 * 1024) throw new StreamError();
      buffer += decoder.decode(result.value, { stream: true });
      let boundary = /\r?\n\r?\n/.exec(buffer);
      while (boundary) {
        frame(buffer.slice(0, boundary.index));
        buffer = buffer.slice(boundary.index + boundary[0].length);
        boundary = /\r?\n\r?\n/.exec(buffer);
      }
      if (buffer.length > 200000) throw new StreamError();
    }
    if (!done || signal?.aborted) throw new StreamError();
  } catch {
    throw new StreamError();
  } finally {
    signal?.removeEventListener("abort", cancel);
    await reader.cancel().catch(() => {});
    reader.releaseLock();
  }
}
