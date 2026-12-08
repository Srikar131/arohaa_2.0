import {
  CheckCircle,
  CircleDashed,
  Clock,
  WarningCircle,
  XCircle,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import type { ReactNode } from "react";

import { CustomerApiError } from "@/lib/customer-api";
import { type BadgeTone, humanizeStatus, statusTone } from "@/lib/format";

export function PageHeader({
  title,
  subtitle,
  eyebrow,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  eyebrow?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <header className="page-head">
      <div>
        {eyebrow ? <div className="page-eyebrow">{eyebrow}</div> : null}
        <h1>{title}</h1>
        {subtitle ? <p>{subtitle}</p> : null}
      </div>
      {children ? <div className="page-actions">{children}</div> : null}
    </header>
  );
}

/** A single metric in a card, for the older KPI grids. */
export function KpiCard({
  label,
  value,
  hint,
  tone,
}: {
  label: string;
  value: string;
  hint?: string;
  tone?: BadgeTone;
}) {
  return (
    <div className="card" data-tone={tone}>
      <div className="kpi-label">{label}</div>
      <div className={`kpi-value${tone === "warn" ? " text-warn" : ""}`}>{value}</div>
      {hint ? <div className="kpi-sub">{hint}</div> : null}
    </div>
  );
}

/** A metric cell inside a `.stat-strip`. Pass `href` to make the whole cell a link. */
export function Stat({
  label,
  value,
  meta,
  tone,
  icon,
  href,
}: {
  label: string;
  value: ReactNode;
  meta?: ReactNode;
  tone?: BadgeTone;
  icon?: ReactNode;
  href?: string;
}) {
  const body = (
    <>
      <span className="stat-label">
        {icon}
        {label}
      </span>
      <span className="stat-value">{value}</span>
      {meta ? <span className="stat-meta">{meta}</span> : null}
    </>
  );
  return href ? (
    <Link className="stat" data-tone={tone} href={href}>
      {body}
    </Link>
  ) : (
    <div className="stat" data-tone={tone}>
      {body}
    </div>
  );
}

const TONE_ICON: Record<BadgeTone, ReactNode> = {
  ok: <CheckCircle size={13} weight="fill" aria-hidden />,
  warn: <Clock size={13} weight="bold" aria-hidden />,
  bad: <XCircle size={13} weight="fill" aria-hidden />,
  neutral: <CircleDashed size={13} weight="bold" aria-hidden />,
};

export function StatusPill({ status, label }: { status: string; label?: string }) {
  const tone = statusTone(status);
  return (
    <span className="badge" data-tone={tone}>
      {TONE_ICON[tone]}
      {label ?? humanizeStatus(status)}
    </span>
  );
}

export function ErrorNotice({ error }: { error: unknown }) {
  const raw = error instanceof CustomerApiError ? error.message : "";
  const message =
    raw === "Cannot reach API gateway." || !raw
      ? "We could not load this from Arohha just now. Check your connection, then refresh the page."
      : raw;
  return (
    <p className="notice" role="alert">
      <WarningCircle size={18} weight="fill" aria-hidden />
      <span>{message}</span>
    </p>
  );
}

export function EmptyState({
  title,
  detail,
  icon,
  action,
}: {
  title: string;
  detail: ReactNode;
  icon?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty">
      {icon ? <span className="empty-icon">{icon}</span> : null}
      <strong>{title}</strong>
      <p>{detail}</p>
      {action ? <div className="cluster">{action}</div> : null}
    </div>
  );
}

/** A titled surface. `flush` drops body padding for tables and lists that run edge to edge. */
export function Panel({
  title,
  sub,
  icon,
  actions,
  children,
  flush,
  foot,
  id,
}: {
  title?: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  actions?: ReactNode;
  children: ReactNode;
  flush?: boolean;
  foot?: ReactNode;
  id?: string;
}) {
  return (
    <section className="panel" id={id}>
      {title || actions ? (
        <div className="panel-head">
          <div>
            {title ? (
              <h2 className="panel-title">
                {icon}
                {title}
              </h2>
            ) : null}
            {sub ? <p className="panel-sub">{sub}</p> : null}
          </div>
          {actions ? <div className="cluster">{actions}</div> : null}
        </div>
      ) : null}
      {flush ? children : <div className="panel-body">{children}</div>}
      {foot ? <div className="panel-foot">{foot}</div> : null}
    </section>
  );
}

/** Initial-letter monogram used for AI employees. */
export function Avatar({
  name,
  paused,
  size,
}: {
  name: string;
  paused?: boolean;
  size?: "sm" | "lg";
}) {
  const initial = (name.trim().charAt(0) || "A").toUpperCase();
  return (
    <span className="avatar" data-size={size} data-paused={paused ? "true" : undefined} aria-hidden>
      {initial}
    </span>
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
