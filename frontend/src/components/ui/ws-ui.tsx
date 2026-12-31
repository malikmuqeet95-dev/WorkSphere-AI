import Link from "next/link";
import type { ComponentProps, ReactNode } from "react";
import styles from "./ws-ui.module.css";

export { styles };
export function Brand({ compact = false }: { compact?: boolean }) {
  return (
    <Link href="/" className={styles.brand} aria-label="WorkSphere AI home">
      <span className={styles.mark} aria-hidden="true">
        <Icon name="layers" size={23} />
      </span>
      {!compact && (
        <span>
          WorkSphere <strong>AI</strong>
        </span>
      )}
    </Link>
  );
}
export function Notice({
  children,
  error = false,
}: {
  children: ReactNode;
  error?: boolean;
}) {
  return (
    <div
      className={error ? styles.error : styles.notice}
      role={error ? "alert" : "status"}
    >
      <Icon name="info" size={16} />
      <div>{children}</div>
    </div>
  );
}
export function Loading({ label = "Loading your workspace…" }: { label?: string }) {
  return (
    <div className={styles.loading} role="status">
      <span className={styles.spinner} aria-hidden="true" />
      {label}
    </div>
  );
}
export function EmptyState({
  title,
  children,
}: {
  title: string;
  children: ReactNode;
}) {
  return (
    <div className={styles.empty}>
      <span className={styles.emptyIcon} aria-hidden="true">
        <Icon name="spark" size={24} />
      </span>
      <h2>{title}</h2>
      {children}
    </div>
  );
}
export function formatDate(value: string) {
  const date = new Date(value);
  return Number.isNaN(date.getTime())
    ? "Unknown"
    : new Intl.DateTimeFormat("en", { dateStyle: "medium" }).format(date);
}

export { EmptyState as Empty };
export function Card({ className = "", ...props }: ComponentProps<"section">) {
  return <section className={styles.panel + " " + className} {...props} />;
}
export function PageHeader(props: ComponentProps<"div">) {
  return <div className={styles.pageHeader} {...props} />;
}
export function Button({
  variant = "primary",
  className = "",
  ...props
}: ComponentProps<"button"> & { variant?: "primary" | "secondary" }) {
  return <button className={styles[variant] + " " + className} {...props} />;
}
export function Input(props: ComponentProps<"input">) {
  return <input className={styles.control} {...props} />;
}
export function Textarea(props: ComponentProps<"textarea">) {
  return <textarea className={styles.control} {...props} />;
}
export function Select(props: ComponentProps<"select">) {
  return <select className={styles.control} {...props} />;
}
export function Badge({ status, children }: { status: string; children?: ReactNode }) {
  return (
    <span className={styles.badge} data-status={status}>
      {children ?? status.replaceAll("_", " ")}
    </span>
  );
}
const paths = {
  layers: "M2 7 12 2l10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5",
  grid: "M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z",
  spark: "M10 4Q11 13 19 13Q11 14 10 22Q9 14 1 13Q11 12 10 4Z M19 2v6m-3-3h6",
  file: "M5 2h9l5 5v15H5z M14 2v6h5 M9 12h6m-6 4h5",
  flow: "M3 3h6v6H3z M15 15h6v6h-6z M6 9v6q0 3 3 3h6 M15 3h6v6h-6z M9 6h6",
  pulse: "M2 12h5l3-9 4 18 3-9h5",
  arrow: "M4 12h16m-6-6 6 6-6 6",
  menu: "M3 6h18M3 12h18M3 18h18",
  close: "M6 6l12 12M6 18 18 6",
  upload: "M12 16V3m-5 5 5-5 5 5M3 15v5h18v-5",
  check: "M12 2 3 6v5q0 7 9 11 9-4 9-11V6z M8 12l3 3 5-6",
  info: "M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 11v5m0-9v.5",
  logout: "M10 3H4v18h6 M9 12h12m-5-5 5 5-5 5",
  chat: "M3 4h18v13H9l-6 4z M8 9h8m-8 4h5",
};
export function Icon({ name, size = 18 }: { name: keyof typeof paths; size?: number }) {
  return (
    <svg
      aria-hidden="true"
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.75"
      strokeLinejoin="round"
      strokeLinecap="round"
    >
      <path d={paths[name]} />
    </svg>
  );
}
