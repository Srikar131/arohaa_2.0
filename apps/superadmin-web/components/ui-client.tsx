"use client";

import { WarningCircle } from "@phosphor-icons/react";
import type { ReactNode } from "react";

import type { Tone } from "@/lib/format";

/** The same badge as components/ui.tsx, for components that run in the browser. */
export function Badge({ tone = "neutral", children }: { tone?: Tone; children: ReactNode }) {
  return (
    <span className="badge" data-tone={tone}>
      {children}
    </span>
  );
}

export function Notice({ tone = "bad", children }: { tone?: "bad" | "warn" | "info"; children: ReactNode }) {
  return (
    <p className="notice" data-tone={tone} role={tone === "bad" ? "alert" : "status"}>
      <WarningCircle size={16} weight="bold" />
      <span>{children}</span>
    </p>
  );
}

/** Read a JSON answer from one of this app's own routes, turning an error body into a message. */
export async function readJson<T>(response: Response): Promise<T> {
  const body: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    const message = (body as { error?: unknown } | null)?.error;
    throw new Error(typeof message === "string" ? message : `The request failed (HTTP ${response.status}).`);
  }
  return body as T;
}
