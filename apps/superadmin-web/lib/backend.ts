/**
 * The two services behind the Control Room, called only from this app's server:
 * the API gateway's admin plane (what happened) and the voice worker's control routes
 * (start a call, try a voice, ask a model). Neither is reachable from a browser.
 */

import { gatewayBaseUrl } from "@/lib/gateway";
import type {
  BillingPlan,
  BusinessCallSummary,
  Call,
  CallDetail,
  DidNumber,
  EmployeeRow,
  Escalation,
  FinOpsAlert,
  FinOpsCallCogs,
  FinOpsPnl,
  LabOptions,
  Lead,
  Overview,
  SipTrunk,
  SystemLogsResponse,
  Tenant,
  TenantAgentSummary,
  TenantDetail,
  VendorRateCard,
} from "@/lib/types";

export class BackendError extends Error {
  constructor(
    message: string,
    readonly status: number | null = null,
  ) {
    super(message);
  }
}

export function workerBaseUrl(): string {
  const configured = process.env.WORKER_URL?.trim();
  return (configured ? configured : "http://127.0.0.1:8088").replace(/\/+$/, "");
}

function describe(service: string, error: unknown, timeoutMs: number): string {
  if (error instanceof Error && (error.name === "TimeoutError" || error.name === "AbortError")) {
    return `The ${service} did not answer within ${Math.round(timeoutMs / 1000)} s.`;
  }
  const code = (error as { cause?: { code?: unknown } } | null)?.cause?.code;
  return typeof code === "string"
    ? `The ${service} cannot be reached (${code}).`
    : `The ${service} cannot be reached.`;
}

export async function gatewayFetch(path: string, init: RequestInit = {}, timeoutMs = 8000): Promise<Response> {
  const token = process.env.ADMIN_API_TOKEN?.trim();
  if (!token) throw new BackendError("ADMIN_API_TOKEN is not set for the Control Room.");
  try {
    return await fetch(`${gatewayBaseUrl()}/admin/v1${path}`, {
      ...init,
      cache: "no-store",
      headers: { ...(init.headers ?? {}), Authorization: `Bearer ${token}` },
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    throw new BackendError(describe("API gateway", error, timeoutMs));
  }
}

async function gatewayJson<T>(path: string): Promise<T> {
  const response = await gatewayFetch(path);
  if (response.status === 404) throw new BackendError("Not found.", 404);
  if (!response.ok) {
    throw new BackendError(`The API gateway answered with HTTP ${response.status}.`, response.status);
  }
  return (await response.json()) as T;
}

export async function workerFetch(path: string, init: RequestInit = {}, timeoutMs = 25000): Promise<Response> {
  try {
    return await fetch(`${workerBaseUrl()}${path}`, {
      ...init,
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch (error) {
    throw new BackendError(describe("voice worker", error, timeoutMs));
  }
}

export const getOverview = (hours: number) => gatewayJson<Overview>(`/overview?hours=${hours}`);

export const getTenants = async () => (await gatewayJson<{ tenants: Tenant[] }>("/tenants")).tenants;

export const getCallsSummary = async () =>
  (await gatewayJson<{ businesses: BusinessCallSummary[] }>("/calls/summary")).businesses;

export function getCalls(filters: { tenant?: string; status?: string; before?: string; limit?: number }) {
  const query = new URLSearchParams();
  if (filters.tenant) query.set("tenant", filters.tenant);
  if (filters.status) query.set("status", filters.status);
  if (filters.before) query.set("before", filters.before);
  query.set("limit", String(filters.limit ?? 50));
  return gatewayJson<{ calls: Call[]; next_before: string | null }>(`/calls?${query}`);
}

export const getEscalations = async (status: string) =>
  (await gatewayJson<{ escalations: Escalation[] }>(`/escalations?status=${encodeURIComponent(status)}`))
    .escalations;

export async function closeEscalation(id: string): Promise<void> {
  const response = await gatewayFetch(`/escalations/${encodeURIComponent(id)}/close`, { method: "POST" });
  if (!response.ok) {
    throw new BackendError(`The API gateway answered with HTTP ${response.status}.`, response.status);
  }
}

export const getLeads = async () => (await gatewayJson<{ leads: Lead[] }>("/leads")).leads;

/** Queue a lead for a business. The gateway's own words say why when it refuses one. */
export async function addLead(lead: {
  tenant: string;
  phone: string;
  name?: string;
  note?: string;
  source?: string;
}): Promise<void> {
  const response = await gatewayFetch("/leads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(lead),
  });
  if (response.ok) return;
  const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  const detail = typeof body?.detail === "string" ? body.detail : `The API gateway answered with HTTP ${response.status}.`;
  throw new BackendError(detail.charAt(0).toUpperCase() + detail.slice(1), response.status);
}

export const getCall = (id: string) => gatewayJson<CallDetail>(`/calls/${encodeURIComponent(id)}`);

export async function getLabOptions(): Promise<LabOptions> {
  const response = await workerFetch("/lab/options", {}, 5000);
  if (!response.ok) throw new BackendError(`The voice worker answered with HTTP ${response.status}.`, response.status);
  return (await response.json()) as LabOptions;
}

export interface ServiceCheck {
  name: string;
  ok: boolean;
  detail: string;
  latencyMs: number;
}

async function check(name: string, url: string, okDetail: (body: unknown) => string): Promise<ServiceCheck> {
  const started = performance.now();
  const elapsed = () => Math.round(performance.now() - started);
  try {
    const response = await fetch(url, { cache: "no-store", signal: AbortSignal.timeout(3000) });
    const body: unknown = await response.json().catch(() => null);
    return {
      name,
      ok: response.ok,
      detail: response.ok ? okDetail(body) : `HTTP ${response.status}`,
      latencyMs: elapsed(),
    };
  } catch (error) {
    return { name, ok: false, detail: describe(name, error, 3000), latencyMs: elapsed() };
  }
}

/** Live checks of the services on this server, made at the moment the page is rendered. */
export function checkServices(): Promise<ServiceCheck[]> {
  return Promise.all([
    check("API gateway", `${gatewayBaseUrl()}/readyz`, () => "PostgreSQL and Redis answer"),
    check("Voice worker", `${workerBaseUrl()}/readyz`, () => "LiveKit reachable"),
  ]);
}

async function gatewayJsonWrite<T>(path: string, body: unknown, method = "POST"): Promise<T> {
  const response = await gatewayFetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const parsed = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    const detail =
      typeof parsed?.detail === "string"
        ? parsed.detail
        : `The API gateway answered with HTTP ${response.status}.`;
    throw new BackendError(detail, response.status);
  }
  return (await response.json()) as T;
}

export const getFinOpsPnl = (days = 30) => gatewayJson<FinOpsPnl>(`/finops/pnl?days=${days}`);

export const getFinOpsCalls = async (limit = 50) =>
  (await gatewayJson<{ calls: FinOpsCallCogs[] }>(`/finops/calls?limit=${limit}`)).calls;

export const getFinOpsAlerts = async (thresholdPct = 20) =>
  (await gatewayJson<{ alerts: FinOpsAlert[] }>(`/finops/alerts?threshold_pct=${thresholdPct}`)).alerts;

export const getRateCards = async () =>
  (await gatewayJson<{ rate_cards: VendorRateCard[] }>("/finops/rate-cards")).rate_cards;

export const getBillingPlans = async () =>
  (await gatewayJson<{ plans: BillingPlan[] }>("/finops/plans")).plans;

export const upsertBillingPlan = (body: Record<string, unknown>) =>
  gatewayJsonWrite<BillingPlan>("/finops/plans", body);

export const assignTenantPlan = (tenantId: string, planSlug: string) =>
  gatewayJsonWrite<Record<string, unknown>>(
    `/finops/tenants/${encodeURIComponent(tenantId)}/plan`,
    { plan_slug: planSlug },
  );

export const getSipTrunks = async () =>
  (await gatewayJson<{ trunks: SipTrunk[] }>("/fleet/trunks")).trunks;

export const upsertSipTrunk = (body: Record<string, unknown>) =>
  gatewayJsonWrite<SipTrunk>("/fleet/trunks", body);

export const getDidNumbers = async () =>
  (await gatewayJson<{ numbers: DidNumber[] }>("/fleet/numbers")).numbers;

export const upsertDidNumber = (body: Record<string, unknown>) =>
  gatewayJsonWrite<DidNumber>("/fleet/numbers", body);

export const seedDidPool = () =>
  gatewayJsonWrite<{ seeded: number; numbers: DidNumber[] }>("/fleet/seed-pool", {});

export const getTenantAgents = async (slug: string) =>
  (await gatewayJson<{ agents: TenantAgentSummary[] }>(`/tenants/${encodeURIComponent(slug)}/agents`)).agents;

/** Every business's AI employees, with the calls each one takes. */
export const getEmployees = async () => (await gatewayJson<{ agents: EmployeeRow[] }>("/agents")).agents;

/** What a reply set off (apps/api-gateway/escalation_service.py, apply_owner_reply). */
export interface EscalationReplyResult {
  status: string;
  promoted_to_fact_graph: boolean;
  fact: { fact_graph_id: string; version_number: number; policy_key: string; languages: string[] } | null;
  fact_not_saved_reason: string | null;
  callback_scheduled: boolean;
  callback: { lead_id: string; campaign_id: string; next_attempt_at: string; calling_window: string } | null;
  callback_not_scheduled_reason: string | null;
}

export const replyToEscalation = (
  id: string,
  body: { reply_text: string; save_to_fact_graph: boolean; schedule_callback: boolean; fact_topic?: string },
) => gatewayJsonWrite<EscalationReplyResult>(`/escalations/${encodeURIComponent(id)}/reply`, body);

export const creditTenantWallet = (tenantId: string, amountPaise: number, operationId?: string) =>
  gatewayJsonWrite<{
    tenant_id: string;
    credited_paise: number;
    already_credited?: boolean;
    wallet_balance_paise: number;
  }>(`/tenants/${encodeURIComponent(tenantId)}/credit`, {
    amount_paise: amountPaise,
    ...(operationId ? { operation_id: operationId } : {}),
  });

export const updateTenantCompliance = (
  tenantId: string,
  body: {
    kyc_status: string;
    a2p_declaration_ref?: string | null;
    dlt_entity_id?: string | null;
    account_status?: "ACTIVE" | "OFFBOARDED";
  },
) =>
  gatewayJsonWrite<{
    tenant_id: string;
    kyc_status: string;
    a2p_declaration_ref: string | null;
    dlt_entity_id?: string | null;
    account_status?: string;
  }>(
    `/tenants/${encodeURIComponent(tenantId)}/compliance`,
    body,
    "PATCH",
  );

export const getTenantDetail = (tenantId: string) =>
  gatewayJson<TenantDetail>(`/tenants/${encodeURIComponent(tenantId)}`);

export const updateTenantAgent = (
  tenantId: string,
  agentId: string,
  body: Record<string, unknown>,
) =>
  gatewayJsonWrite<TenantAgentSummary>(
    `/tenants/${encodeURIComponent(tenantId)}/agents/${encodeURIComponent(agentId)}`,
    body,
    "PATCH",
  );

export const createTenantAgent = (tenantId: string, body: Record<string, unknown>) =>
  gatewayJsonWrite<TenantAgentSummary>(
    `/tenants/${encodeURIComponent(tenantId)}/agents`,
    body,
  );

export const sovereignUnlockTenant = (tenantId: string, creditPaise = 50000, operationId?: string) =>
  gatewayJsonWrite<{
    tenant_id: string;
    kyc_status: string;
    account_status: string;
    a2p_declaration_ref: string;
    active_fact_graph_id: string;
    credited_paise: number;
    already_credited?: boolean;
  }>(`/tenants/${encodeURIComponent(tenantId)}/unlock-all`, {
    credit_paise: creditPaise,
    ...(operationId ? { operation_id: operationId } : {}),
  });

export const launchTenantCampaign = (
  tenantId: string,
  body: {
    name: string;
    agent_id?: string | null;
    calling_window: "TRAI_09_21_IST" | "ANYTIME_24X7";
    call_category?: string;
    trai_route?: string;
    leads: Array<{ phone: string; name?: string; note?: string }>;
    start_immediately?: boolean;
  },
) =>
  gatewayJsonWrite<{
    campaign_id: string;
    name: string;
    status: string;
    calling_window: string;
    added: number;
    updated: number;
    invalid: Array<{ row: number; phone: string; error: string }>;
  }>(`/tenants/${encodeURIComponent(tenantId)}/campaigns/launch`, body);

export const updateTenantCampaign = (
  tenantId: string,
  campaignId: string,
  body: { status: "DRAFT" | "RUNNING" | "PAUSED"; calling_window?: "TRAI_09_21_IST" | "ANYTIME_24X7" },
) =>
  gatewayJsonWrite<{
    campaign_id: string;
    status: string;
    calling_window: string;
  }>(
    `/tenants/${encodeURIComponent(tenantId)}/campaigns/${encodeURIComponent(campaignId)}`,
    body,
    "PATCH",
  );

export const assignTenantDid = (tenantId: string, numberId: string) =>
  gatewayJsonWrite<Record<string, unknown>>(
    `/tenants/${encodeURIComponent(tenantId)}/numbers/assign`,
    { number_id: numberId },
  );

export const releaseTenantDid = (tenantId: string, numberId: string) =>
  gatewayJsonWrite<{ released: boolean }>(
    `/tenants/${encodeURIComponent(tenantId)}/numbers/${encodeURIComponent(numberId)}/release`,
    {},
  );

export const impersonateTenant = (tenantId: string) =>
  gatewayJsonWrite<{ access_token: string; tenant_id: string; slug: string }>(
    `/tenants/${encodeURIComponent(tenantId)}/impersonate`,
    {},
  );

export function getSystemLogs(params: {
  limit?: number;
  source?: string;
  level?: string;
}): Promise<SystemLogsResponse> {
  const query = new URLSearchParams();
  query.set("limit", String(params.limit ?? 200));
  if (params.source && params.source !== "all") query.set("source", params.source);
  if (params.level && params.level !== "ALL") query.set("level", params.level);
  return gatewayJson<SystemLogsResponse>(`/logs?${query}`);
}
