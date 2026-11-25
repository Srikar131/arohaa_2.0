import type { ReactNode } from "react";

import { CustomerApiError } from "@/lib/customer-api";
import { humanizeStatus, statusTone } from "@/lib/format";

export function PageHeader({
  title,
  subtitle,
  children,
}: {
  title: string;
  subtitle?: string;
  children?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {subtitle ? <p>{subtitle}</p> : null}
      </div>
      {children}
    </header>
  );
}

export function KpiCard({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="card" style={{ marginBottom: 0 }}>
      <div className="kpi-label">{label}</div>
      <div className="kpi-value">{value}</div>
      {hint ? <div className="kpi-sub">{hint}</div> : null}
    </div>
  );
}

export function StatusPill({ status }: { status: string }) {
  return (
    <span className="badge" data-tone={statusTone(status)}>
      {humanizeStatus(status)}
    </span>
  );
}

export function ErrorNotice({ error }: { error: unknown }) {
  const message =
    error instanceof CustomerApiError ? error.message : "Could not load data from gateway.";
  return (
    <p className="notice" role="alert">
      {message}
    </p>
  );
}

export function EmptyState({ title, detail }: { title: string; detail: string }) {
  return (
    <div className="card">
      <strong>{title}</strong>
      <p className="muted" style={{ margin: "6px 0 0", fontSize: 14 }}>
        {detail}
      </p>
    </div>
  );
}

export async function tryLoad<T>(
  fn: () => Promise<T>,
): Promise<{ data: T; error: null } | { data: null; error: unknown }> {
  try {
    return { data: await fn(), error: null };
  } catch (error) {
    return { data: null, error };
  }
}
