/** What the AI employees page says about each employee: its job, its voice, the calls it takes, and its test. */

import { language } from "@/lib/format";
import { LAB_ROLES } from "@/lib/lab-employee";
import type { EmployeeRow, TtsEngineOption } from "@/lib/types";

/** "Campaign caller (the agent calls)" becomes "Campaign caller". */
export function roleLabel(role: string): string {
  const known = LAB_ROLES.find((r) => r.value === role)?.label;
  return known ? known.replace(/\s*\(.*\)$/, "") : role.replaceAll("_", " ").toLowerCase();
}

/** Whether the employee answers the calls or places them. */
export function roleDirection(role: string): string {
  return role === "INBOUND_RECEPTIONIST" ? "answers calls" : "places calls";
}

/** "Telugu", or "Telugu, also Hindi and English" when it follows the caller into them. */
export function languagesOf(row: EmployeeRow): string {
  const main = language(row.primary_language);
  const strict = row.voice_config?.language_mode === "STRICT";
  const others = (row.supported_languages ?? []).filter((code) => code !== row.primary_language);
  if (strict || others.length === 0) return main;
  const names = others.map(language);
  const list = names.length === 1 ? names[0] : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
  return `${main}, also ${list}`;
}

/** The voice it speaks its main language in, by name, and whose voice it is. */
export function voiceOf(row: EmployeeRow, engines: TtsEngineOption[]): { name: string; engine: string | null } {
  const config = row.voice_config ?? {};
  const voices =
    config.voices && typeof config.voices === "object" ? (config.voices as Record<string, unknown>) : {};
  const id = typeof voices[row.primary_language] === "string" ? String(voices[row.primary_language]) : "";
  const engineId = typeof config.tts_engine === "string" && config.tts_engine ? config.tts_engine : null;
  if (!id) return { name: "The plan's voice", engine: null };
  const holds = (engine: TtsEngineOption) => Object.values(engine.voices).some((list) => list.some((v) => v.id === id));
  const engine = engines.find((e) => e.id === engineId && holds(e)) ?? engines.find(holds);
  const voice = engine ? Object.values(engine.voices).flat().find((v) => v.id === id) : undefined;
  return { name: voice?.name ?? id, engine: engine?.label ?? engineId };
}

export interface EmployeeWork {
  /** The real calls it takes. */
  takes: string[];
  /** Why it takes none, or fewer than it is set to. */
  note: string | null;
}

/**
 * The real calls it takes. A call goes to the employee its line, the forwarding or its campaign
 * names; one that names nobody, or names a paused employee, goes to the business's default.
 */
export function workOf(row: EmployeeRow): EmployeeWork {
  const named = [
    ...row.phone_lines.map((line) => `Line ${line}`),
    ...(row.answers_forwarded ? ["Forwarded calls"] : []),
    ...(row.campaigns_running > 0
      ? [row.campaigns_running === 1 ? "1 running campaign" : `${row.campaigns_running} running campaigns`]
      : []),
  ];
  if (row.account_status !== "ACTIVE") return { takes: [], note: "Its business is offboarded." };
  if (row.active_fact_version === null) {
    return { takes: [], note: "Its business has no saved facts yet, so no call can start." };
  }
  if (!row.is_active) {
    return {
      takes: [],
      note:
        named.length > 0
          ? `Paused. What is set to it (${named.join(", ")}) goes to the default employee meanwhile.`
          : "Paused, so it takes no real calls.",
    };
  }
  const takes = [...named];
  if (row.default_incoming) takes.push("Default for incoming calls");
  if (row.default_outgoing) takes.push("Default for outgoing calls");
  return { takes, note: takes.length === 0 ? "No line, forwarding or campaign is set to it yet." : null };
}

/** The Voice Lab's "Try a business" tab, with this employee chosen. Ids only, nothing personal. */
export function testHref(row: EmployeeRow): string {
  const query = new URLSearchParams({ business: row.tenant, employee: row.agent_id });
  return `/live?${query.toString()}`;
}

/** Why the Voice Lab cannot test this employee yet, or null when it can. */
export function testBlocker(row: EmployeeRow): string | null {
  return row.active_fact_version === null
    ? "Its business has no saved facts yet. Save them on the business's page, then test."
    : null;
}
