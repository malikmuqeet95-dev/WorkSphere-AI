/** Typed HTTP and memory-only authentication. No browser storage of credentials. */
export type UserProfile = {
  id: string;
  email: string;
  full_name: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
};

export type Workspace = {
  id: string;
  name: string;
  description: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
};

export type Page<T> = {
  items: T[];
  total: number;
  limit: number;
  offset: number;
};
export type AccessGrant = {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
};
export type LoginInput = { email: string; password: string };
export type RegisterInput = LoginInput & { full_name: string };
export type RequestOptions = {
  method?: "GET" | "POST" | "PATCH" | "DELETE";
  body?: unknown;
  response?: "blob" | "stream";
  token?: string;
  cookie?: boolean;
  csrf?: boolean;
  signal?: AbortSignal;
};
export type Transport = <T>(path: string, options?: RequestOptions) => Promise<T>;

export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly requestId?: string;
  constructor(status: number, code: string, message: string, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export function errorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.code === "STORAGE_UNAVAILABLE") {
      const reference = error.requestId ? ` Request ID: ${error.requestId}` : "";
      return "Document storage is unavailable. Contact your administrator." + reference;
    }
    if (error.code === "CONNECTORS_MIGRATION")
      return "Connectors require database migration 0003_connectors.";
    if (error.code === "CONNECTORS_DISABLED")
      return "Configure WS_CONNECTOR_KEY on the API and worker to enable imports.";
    if (error.status === 429) return "Too many requests. Please wait and try again.";
    if (error.status === 503 || error.status === 0)
      return "The service is unavailable. Please try again.";
    if (error.status === 401) return "Your credentials or session are no longer valid.";
    if (error.status === 403) return "This action is not permitted.";
    if (error.status === 404)
      return "This resource is unavailable or you no longer have access.";
    if (error.status === 409) return "This action conflicts with an existing record.";
    if (error.status === 413) return "File exceeds the 20 MiB limit.";
    if (error.status === 415)
      return "Choose a PDF, DOCX, TXT, CSV, XLSX, PNG or JPEG file.";
    if (error.status === 422) return "Please check the information you entered.";
  }
  return "Something went wrong. Please try again.";
}

export function createTransport(
  base: string,
  fetcher: typeof fetch = fetch,
  browserOrigin = typeof window === "undefined" ? undefined : window.location.origin,
): Transport {
  const url = new URL(base);
  if (
    !["http:", "https:"].includes(url.protocol) ||
    url.username ||
    url.password ||
    url.search ||
    url.hash ||
    url.pathname.replace(/\/$/, "") !== "/api/v1"
  ) {
    throw new Error("API base must be an HTTP(S) URL ending in /api/v1");
  }
  const root = url.href.replace(/\/$/, "");
  return async <T>(path: string, options: RequestOptions = {}): Promise<T> => {
    if (
      !path.startsWith("/") ||
      path.startsWith("//") ||
      path.includes("\\") ||
      path.includes("#")
    ) {
      throw new Error("Expected an API-relative path");
    }
    const target = new URL(root + path);
    if (target.origin !== url.origin || !target.pathname.startsWith("/api/v1/")) {
      throw new Error("API path escapes base URL");
    }
    // Keep the HttpOnly refresh cookie first-party across separate HTTPS sites.
    // Bearer traffic (including uploads and streams) still goes straight to the API.
    const useSessionProxy =
      browserOrigin &&
      url.protocol === "https:" &&
      url.origin !== browserOrigin &&
      options.cookie &&
      ["/auth/login", "/auth/refresh", "/auth/logout"].includes(path);
    const endpoint = useSessionProxy ? new URL(target.pathname, browserOrigin) : target;
    const headers = new Headers({
      Accept: options.response === "stream" ? "text/event-stream" : "application/json",
    });
    const multipart = options.body instanceof FormData;
    if (options.body !== undefined && !multipart)
      headers.set("Content-Type", "application/json");
    if (options.csrf) headers.set("X-CSRF-Protection", "1");
    if (options.token) headers.set("Authorization", "Bearer " + options.token);
    let response: Response;
    try {
      response = await fetcher(endpoint, {
        method: options.method ?? "GET",
        headers,
        body:
          options.body === undefined
            ? undefined
            : multipart
              ? (options.body as FormData)
              : JSON.stringify(options.body),
        credentials: options.cookie ? "include" : "omit",
        cache: "no-store",
        redirect: "error",
        signal: options.signal,
      });
    } catch (error) {
      if (options.signal?.aborted) throw error;
      throw new ApiError(0, "NETWORK_ERROR", "Unable to reach the API.");
    }
    if (response.ok && options.response === "stream") {
      if (
        !response.body ||
        !response.headers
          .get("Content-Type")
          ?.toLowerCase()
          .startsWith("text/event-stream")
      ) {
        await response.body?.cancel().catch(() => {});
        throw new ApiError(0, "INVALID_RESPONSE", "Invalid streaming response.");
      }
      return response.body as T;
    }
    if (response.status === 204) return undefined as T;
    if (response.ok && options.response === "blob") {
      if (!response.headers.get("Content-Type")?.startsWith("application/octet-stream"))
        throw new ApiError(0, "INVALID_RESPONSE", "Invalid download response.");
      return (await response.blob()) as T;
    }
    let data: unknown;
    try {
      data = await response.json();
    } catch {
      data = null;
    }
    if (!response.ok) {
      const shape = data as {
        error?: { code?: string; request_id?: string };
      } | null;
      throw new ApiError(
        response.status,
        typeof shape?.error?.code === "string" ? shape.error.code : "HTTP_ERROR",
        "Request failed.",
        response.headers.get("X-Request-ID") ?? undefined,
      );
    }
    if (data === null)
      throw new ApiError(0, "INVALID_RESPONSE", "Invalid server response.");
    return data as T;
  };
}

type SessionState =
  | { status: "loading"; user: null }
  | { status: "guest"; user: null }
  | { status: "unavailable"; user: null }
  | { status: "authenticated"; user: UserProfile };
export const INITIAL_SESSION: SessionState = { status: "loading", user: null };
type Lock = <T>(operation: () => Promise<T>) => Promise<T>;
function makeSerialLock(): Lock {
  let tail: Promise<unknown> = Promise.resolve();
  return (operation) => {
    const next = tail.then(operation);
    tail = next.then(
      () => undefined,
      () => undefined,
    );
    return next;
  };
}
const fallbackLock = makeSerialLock();

const COOKIE_POST: RequestOptions = {
  method: "POST",
  cookie: true,
  csrf: true,
};
function changed(): ApiError {
  return new ApiError(401, "SESSION_CHANGED", "Session changed.");
}
function tokenFrom(grant: AccessGrant): string {
  if (
    typeof grant?.access_token !== "string" ||
    !grant.access_token ||
    grant.token_type !== "bearer"
  ) {
    throw new ApiError(0, "INVALID_GRANT", "Invalid authentication response.");
  }
  return grant.access_token;
}

/** One instance per browser app layout. Calls are serialized across tabs by Web Locks when available. */
export class SessionClient {
  private state: SessionState = INITIAL_SESSION;
  private access: string | null = null;
  private generation = 0;
  private pending: Promise<void> | null = null;
  private started = false;
  private listeners = new Set<() => void>();
  private transport: Transport;
  private lock: Lock;
  private notify: () => void = () => {};
  constructor(transport: Transport, lock: Lock = makeSerialLock()) {
    this.transport = transport;
    this.lock = lock;
  }
  getSnapshot = (): SessionState => this.state;
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  private publish(state: SessionState) {
    this.state = state;
    this.listeners.forEach((listener) => listener());
  }
  setChangeNotifier(callback: () => void) {
    this.notify = callback;
  }
  invalidate = () => {
    this.generation++;
    this.access = null;
    this.publish({ status: "guest", user: null });
  };
  private check(generation: number) {
    if (this.generation !== generation) throw changed();
  }
  private async acceptGrant(
    grant: AccessGrant,
    generation: number,
    expectedUser?: string,
  ) {
    const token = tokenFrom(grant);
    const user = await this.transport<UserProfile>("/auth/me", { token });
    this.check(generation);
    // A cookie shared by another tab may now belong to a different account.
    // Never replay an existing authenticated request under that other identity.
    if (expectedUser !== undefined && user.id !== expectedUser) {
      this.invalidate();
      throw changed();
    }
    this.access = token;
    this.publish({ status: "authenticated", user });
  }
  restore = (): Promise<void> => {
    if (this.started) return this.pending ?? Promise.resolve();
    this.started = true;
    return this.refresh();
  };
  refresh = (): Promise<void> => {
    if (this.pending) return this.pending;
    const generation = this.generation;
    const expectedUser = this.state.user?.id;
    const operation = this.lock(async () => {
      this.check(generation);
      try {
        const grant = await this.transport<AccessGrant>("/auth/refresh", COOKIE_POST);
        this.check(generation);
        await this.acceptGrant(grant, generation, expectedUser);
      } catch (error) {
        this.check(generation);
        this.access = null;
        this.publish({
          status:
            error instanceof ApiError && error.status === 401 ? "guest" : "unavailable",
          user: null,
        });
        throw error;
      }
    });
    this.pending = operation.finally(() => {
      this.pending = null;
    });
    return this.pending;
  };
  register = async (input: RegisterInput): Promise<UserProfile> =>
    this.transport<UserProfile>("/auth/register", {
      ...COOKIE_POST,
      body: input,
    });

  login = async (input: LoginInput): Promise<void> => {
    const generation = ++this.generation;
    await this.lock(async () => {
      this.check(generation);
      const grant = await this.transport<AccessGrant>("/auth/login", {
        ...COOKIE_POST,
        body: input,
      });
      this.check(generation);
      try {
        await this.acceptGrant(grant, generation);
      } catch (error) {
        this.check(generation);
        this.access = null;
        this.publish({ status: "unavailable", user: null });
        throw error;
      } finally {
        if (this.generation === generation) this.notify();
      }
    });
  };
  logout = async (): Promise<void> => {
    const generation = ++this.generation;
    await this.lock(async () => {
      this.check(generation);
      await this.transport<void>("/auth/logout", COOKIE_POST);
      this.check(generation);
      this.invalidate();
      this.notify();
    });
  };
  request = async <T>(
    path: string,
    options: Omit<RequestOptions, "token" | "cookie" | "csrf"> = {},
  ): Promise<T> => {
    const generation = this.generation;
    const originalToken = this.access;
    if (!originalToken || this.state.status !== "authenticated") throw changed();
    try {
      const data = await this.transport<T>(path, {
        ...options,
        token: originalToken,
      });
      if (options.response === "stream" && this.generation !== generation) {
        await (data as ReadableStream<Uint8Array>).cancel().catch(() => {});
      }
      this.check(generation);
      return data;
    } catch (error) {
      this.check(generation);
      if (
        !(error instanceof ApiError) ||
        error.status !== 401 ||
        options.signal?.aborted
      )
        throw error;
      // A concurrent request might have already completed the refresh.
      if (this.access === originalToken) await this.refresh();
      this.check(generation);
      if (options.signal?.aborted) throw new DOMException("Aborted", "AbortError");
      if (!this.access) throw changed();
      try {
        const data = await this.transport<T>(path, {
          ...options,
          token: this.access,
        });
        if (options.response === "stream" && this.generation !== generation) {
          await (data as ReadableStream<Uint8Array>).cancel().catch(() => {});
        }
        this.check(generation);
        return data;
      } catch (retryError) {
        if (
          this.generation === generation &&
          retryError instanceof ApiError &&
          retryError.status === 401
        ) {
          this.invalidate();
        }
        throw retryError;
      }
    }
  };
}

export const browserLock: Lock = async (operation) => {
  if (typeof navigator !== "undefined" && navigator.locks) {
    return await navigator.locks.request("worksphere-session-v1", operation);
  }
  return fallbackLock(operation);
};
