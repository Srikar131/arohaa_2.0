import { WarningCircle } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import type { ReactNode } from "react";

import { BackendError } from "@/lib/backend";
import { callStatus, type Tone } from "@/lib/format";

export function PageHead({ title, lead, children }: { title: string; lead?: string; children?: ReactNode }) {
  return (
    <header className="page-head">
      <div>
        <h1>{title}</h1>
        {lead ? <p>{lead}</p> : null}
      </div>
      {children}
    </header>
  );
}

export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className="badge" data-tone={tone}>
      {children}
    </span>
  );
}

export function StatusBadge({ status }: { status: string }) {
  const { label, tone } = callStatus(status);
  return <Badge tone={tone}>{label}</Badge>;
}

export function Metric({
  label,
  value,
  unit,
  note,
  tone,
}: {
  label: string;
  value: string;
  unit?: string;
  note?: string;
  tone?: Tone;
}) {
  return (
    <div className="metric" data-tone={tone}>
      <dt>{label}</dt>
      <dd>
        {value}
        {unit ? <small>{unit}</small> : null}
      </dd>
      {note ? <p className="note">{note}</p> : null}
    </div>
  );
}

export function Empty({
  title,
  children,
  action,
}: {
  title: string;
  children: ReactNode;
  action?: { href: string; label: string };
}) {
  return (
    <div className="empty">
      <strong>{title}</strong>
      <p>{children}</p>
      {action ? (
        <Link className="btn btn-primary" href={action.href}>
          {action.label}
        </Link>
      ) : null}
    </div>
  );
}

export function Problem({ error }: { error: unknown }) {
  const message = error instanceof BackendError ? error.message : "Something went wrong while loading this.";
  return (
    <p className="notice" role="alert">
      <WarningCircle size={16} weight="bold" />
      <span>{message}</span>
    </p>
  );
}

/** Run a loader and hand back either its data or the error, so a page can render both. */
export async function attempt<T>(load: () => Promise<T>): Promise<{ data: T; error: null } | { data: null; error: unknown }> {
  try {
    return { data: await load(), error: null };
  } catch (error) {
    return { data: null, error };
  }
}
