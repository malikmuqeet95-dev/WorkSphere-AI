import type { ReactNode } from "react";
import { AuthProvider } from "../../features/auth/ws-auth-provider";
import { styles } from "../../components/ui/ws-ui";
export default function WorkSphereLayout({
  children,
}: {
  children: ReactNode;
}) {
  return (
    <div className={styles.surface}>
      <AuthProvider>{children}</AuthProvider>
    </div>
  );
}
