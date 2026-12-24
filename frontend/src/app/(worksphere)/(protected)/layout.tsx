import { Suspense, type ReactNode } from "react";
import { ProtectedShell } from "../../../components/layout/ws-shell";
import { Loading } from "../../../components/ui/ws-ui";

export default function ProtectedLayout({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={<Loading label="Loading workspace application…" />}>
      <ProtectedShell>{children}</ProtectedShell>
    </Suspense>
  );
}
