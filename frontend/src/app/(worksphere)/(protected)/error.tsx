"use client";

import Link from "next/link";
import { Notice, styles } from "../../../components/ui/ws-ui";

export default function ProtectedError({ reset }: { reset: () => void }) {
  return (
    <section className={styles.panel}>
      <h2>Unable to display this page</h2>
      <Notice error>
        Something went wrong. Please retry or return to your dashboard.
      </Notice>
      <button className={styles.secondary} onClick={reset}>
        Try again
      </button>{" "}
      <Link className={styles.textLink} href="/dashboard">
        Return to dashboard
      </Link>
    </section>
  );
}
