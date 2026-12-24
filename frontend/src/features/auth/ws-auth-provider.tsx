"use client";

import {
  createContext,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  browserLock,
  createTransport,
  INITIAL_SESSION,
  SessionClient,
} from "../../lib/ws-session";

const AuthContext = createContext<SessionClient | null>(null);
const BASE =
  process.env.NEXT_PUBLIC_WORKSPHERE_API_BASE ?? "http://localhost:8000/api/v1";

export function AuthProvider({ children }: { children: ReactNode }) {
  const [client] = useState(
    () => new SessionClient(createTransport(BASE), browserLock),
  );
  useEffect(() => {
    const channel =
      typeof BroadcastChannel !== "undefined"
        ? new BroadcastChannel("worksphere-session-v1")
        : null;
    if (channel) {
      channel.onmessage = (event) => {
        if (event.data === "session-changed") client.invalidate();
      };
    }
    client.setChangeNotifier(() => channel?.postMessage("session-changed"));
    void client.restore().catch(() => {});
    return () => {
      client.setChangeNotifier(() => {});
      channel?.close();
    };
  }, [client]);
  return <AuthContext.Provider value={client}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const client = useContext(AuthContext);
  if (!client) throw new Error("AuthProvider required");
  const state = useSyncExternalStore(
    client.subscribe,
    client.getSnapshot,
    () => INITIAL_SESSION,
  );
  return { client, state };
}
