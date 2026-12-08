import { gatewayBaseUrl } from "@/lib/gateway";
import { getCustomerToken } from "@/lib/session";

export class CustomerApiError extends Error {
  constructor(
    message: string,
    readonly status: number | null = null,
  ) {
    super(message);
  }
}

/** The gateway sends `detail` as a string, or as a list of `{ msg }` objects when validation fails. */
function detailText(body: { detail?: unknown } | null, fallback: string): string {
  const detail = body?.detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const messages = detail
      .map((d) => (d && typeof d === "object" && "msg" in d ? String((d as { msg: unknown }).msg) : ""))
      .filter(Boolean);
    if (messages.length > 0) return messages.join("; ");
  }
  return fallback;
}

export interface RoiKpis {
  total_calls: number;
  resolved_calls: number;
  escalated_calls: number;
  missed_recovered_calls: number;
  no_answer_calls: number;
  compliance_blocked_calls: number;
  converted_outcomes: number;
  answer_rate_pct: number;
  avg_duration_seconds: number;
  median_turn_latency_ms: number;
  p95_turn_latency_ms: number;
  zero_guess_intercepts: number;
  total_spend_paise: number;
  cost_per_conversion_paise: number;
  pending_escalations: number;
  resolved_escalations: number;
}

export interface RoiReport {
  tenant_id: string;
  brand_name: string;
  industry_vertical: string;
  kyc_status: string;
  wallet_balance_paise: number;
  window_days: number;
  kpis: RoiKpis;
  daily_series: Array<{ day: string; calls: number; resolved: number; spend_paise: number }>;
}

export interface CustomerCallSummary {
  call_id: string;
  agent_id: string | null;
  direction: string;
  caller_e164: string | null;
  call_status: string;
  duration_seconds: number;
  charged_amount_paise: number;
  detected_languages: string[];
  p50_turn_latency_ms: number | null;
  p95_turn_latency_ms: number | null;
  structured_extraction: Record<string, unknown>;
  started_at: string;
  ended_at: string | null;
}

export interface CustomerTranscriptEntry {
  speaker?: string;
  kind?: string;
  turn?: number;
  text?: string;
  at_ms?: number;
  language?: string;
  escalated?: boolean;
  reason?: string;
  reasons?: string[];
  llm_error?: string | null;
  ms?: {
    speech_end_to_transcript?: number | null;
    transcript_to_llm_first_text?: number | null;
    transcript_to_first_checked?: number | null;
    transcript_to_first_audio?: number | null;
    speech_end_to_first_audio?: number | null;
    last_loud_frame_to_first_audio?: number | null;
  };
}

export interface CustomerCallDetail extends CustomerCallSummary {
  fact_graph_id: string;
  voice_model_id: string;
  did_or_trunk_e164: string;
  barge_in_count: number;
  zero_guess_intercepts: number;
  transcript_redacted: CustomerTranscriptEntry[];
  recording_s3_uri: string | null;
  has_recording?: boolean;
  call_objective: string | null;
}

export interface AgentVoiceConfig {
  gender?: "male" | "female";
  voices?: Record<string, string>;
  language_mode?: "STRICT" | "AUTO";
  asr_language?: string;
  emotion?: string;
  pace?: number;
  barge_in?: boolean;
  silence_ms?: number;
  guardrail_mode?: "CONVERSATIONAL_GROUNDED" | "STRICT_TEMPLATE";
  disclose_ai_identity?: boolean;
  custom_greeting?: string | null;
  tts_engine?: string;
  unified_voice?: boolean;
  /** The voice picked from the plan's list (GET /customer/v1/voices), and its name. */
  voice_key?: string;
  voice_name?: string;
  ambient_sound?: string;
  ambient_volume?: number;
}

export interface LiveToolParameter {
  name: string;
  description?: string;
  required?: boolean;
}

export interface LiveToolConnector {
  name: string;
  description: string;
  endpoint_url: string;
  method: "GET" | "POST";
  auth_token?: string;
  hmac_secret?: string;
  spoken_key?: string;
  parameters: LiveToolParameter[];
}

export interface CustomerAgent {
  agent_id: string;
  name: string;
  role: string;
  vertical: string;
  persona_name: string;
  primary_language: string;
  supported_languages: string[];
  voice_config?: AgentVoiceConfig;
  trigger_config?: {
    live_tools?: LiveToolConnector[];
    [key: string]: unknown;
  };
  llm_model: string;
  system_instructions: string;
  tools_enabled: string[];
  is_active: boolean;
  created_at: string;
}

/** A voice the business's plan offers (apps/api-gateway/plan_voices.py). */
export interface PlanVoice {
  key: string;
  name: string;
  style: string;
  gender: "male" | "female" | "";
  /** The languages the voice speaks itself. */
  languages: string[];
  outside_india: boolean;
  clone: boolean;
  /** The name of the voice heard in each language. */
  voice_names: Record<string, string>;
}

/** The voice an employee speaks with now. */
export interface CurrentVoice {
  key: string | null;
  name: string;
  on_plan: boolean;
  outside_india: boolean;
  voice_names: Record<string, string>;
  gender: "male" | "female" | "";
}

export interface AmbientPresetItem {
  id: string;
  label: string;
  description: string;
}

export interface VoiceCatalogResponse {
  voices: PlanVoice[];
  current: CurrentVoice | null;
  plan_name: string;
  ambient_presets?: AmbientPresetItem[];
}

export type EntityPriceEntry =
  | string
  | number
  | {
      price_type?: string;
      exact?: number;
      min?: number;
      max?: number;
      duration_mins?: number;
      negotiable?: boolean;
    };

export interface ActiveOfferInput {
  title: string;
  discount_pct?: number | null;
  promo_code?: string;
  details: string;
  valid_until?: string;
  is_active: boolean;
}

export interface KnowledgeReadinessCheck {
  id: string;
  label: string;
  passed: boolean;
  required: boolean;
  tab: "intake" | "catalog" | "offers" | "details" | "policies";
  hint: string;
}

export interface KnowledgeReadiness {
  ready: boolean;
  score_pct: number;
  missing_required: string[];
  missing_recommended: string[];
  checks: KnowledgeReadinessCheck[];
  counts: {
    services: number;
    active_offers: number;
    policies: number;
    about_lines: number;
    agents: number;
  };
}

export interface ExtractedBusinessDraft {
  brand_name: string;
  persona_name: string;
  primary_language: "te-IN" | "hi-IN" | "en-IN";
  business_phone: string;
  address: {
    line1: string;
    city: string;
    state: string;
    pincode: string;
  };
  open_time: string;
  close_time: string;
  sunday_open: boolean;
  items: Array<{
    name: string;
    price_inr: number;
    min_price_inr?: number | null;
    max_price_inr?: number | null;
    duration_mins?: number | null;
    synonyms?: string[];
  }>;
  offers: ActiveOfferInput[];
  policies: Array<{
    key: string;
    decision: "yes" | "no" | "escalate";
    sentence_en: string;
  }>;
  bargaining_policy: "ZERO_DISCOUNT" | "ALLOW_UP_TO_X_PCT";
  max_discount_pct: number;
  about_lines: string[];
  missing_questions: string[];
}

export interface FactGraphVersion {
  fact_graph_id: string;
  version_number: number;
  status: string;
  entity_price_map: Record<string, EntityPriceEntry>;
  hours_map: Record<string, unknown>;
  fact_map: Record<string, unknown>;
  policy_claim_map?: Record<string, unknown>;
  strict_bargaining_policy?: string;
  max_discount_pct?: number | null;
  // Saved values the facts form shows again: assistant name, language, address and "about" lines.
  form?: Record<string, unknown>;
  created_at: string;
}

export function extractEntityPrice(val: EntityPriceEntry | undefined): {
  priceInr: string;
  durationMins: string;
} {
  if (typeof val === "number" && Number.isFinite(val)) {
    return { priceInr: String(Math.max(0, Math.round(val))), durationMins: "" };
  }
  if (typeof val === "string") {
    const rangeMatch = val.match(/(\d+)\s*-\s*(\d+)/);
    if (rangeMatch) {
      return { priceInr: `${rangeMatch[1]}-${rangeMatch[2]}`, durationMins: "" };
    }
    const digits = val.replace(/[^0-9]/g, "");
    return { priceInr: digits || "0", durationMins: "" };
  }
  if (val && typeof val === "object") {
    const dur =
      typeof val.duration_mins === "number" && val.duration_mins > 0
        ? String(val.duration_mins)
        : "";
    if (typeof val.exact === "number" && Number.isFinite(val.exact)) {
      return { priceInr: String(Math.max(0, Math.round(val.exact))), durationMins: dur };
    }
    if (
      typeof val.min === "number" &&
      typeof val.max === "number" &&
      Number.isFinite(val.min) &&
      Number.isFinite(val.max)
    ) {
      return {
        priceInr: `${Math.max(0, Math.round(val.min))}-${Math.max(0, Math.round(val.max))}`,
        durationMins: dur,
      };
    }
  }
  return { priceInr: "", durationMins: "" };
}

export interface CampaignItem {
  campaign_id: string;
  name: string;
  call_category: string;
  trai_route: string;
  status: string;
  calling_window?: "TRAI_09_21_IST" | "ANYTIME_24X7";
  /** The one campaign that new leads from Instant leads and API land in. */
  is_lead_inbox?: boolean;
  agent_id: string | null;
  lead_count: number;
  answered_count: number;
  created_at: string;
}

export interface EscalationItem {
  escalation_id: string;
  call_id: string;
  caller_phone: string | null;
  caller_language: string;
  unverified_question_summary: string | null;
  intent_category: string;
  status: string;
  owner_response_text: string | null;
  promoted_to_fact_graph: boolean;
  created_at: string;
}

export interface IntegrationItem {
  integration_id: string;
  provider: string;
  status: string;
  config: Record<string, unknown>;
  updated_at: string;
}

export interface WebhookEndpointItem {
  webhook_endpoint_id: string;
  url: string;
  events: string[];
  is_active: boolean;
  created_at: string;
}

export interface ApiKeyItem {
  key_id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  last_used_at: string | null;
  revoked_at: string | null;
  created_at: string;
}

export interface BillingSummary {
  wallet_balance_paise: number;
  account: {
    billing_mode: string;
    rate_per_minute_paise: number;
    pulse_cost_paise: number;
    auto_recharge_enabled: boolean;
    gstin: string | null;
  } | null;
  available_plans: Array<{
    plan_id: string;
    slug: string;
    display_name: string;
    billing_mode: string;
    monthly_base_fee_paise: number;
    rate_per_minute_paise: number;
    included_minutes: number;
    max_concurrent_calls: number;
    max_agents: number;
  }>;
  recent_payments: Array<{
    payment_id: string;
    provider_order_id: string | null;
    amount_paise: number;
    purpose: string;
    status: string;
    created_at: string;
  }>;
  gst_invoices: Array<{
    invoice_id: string;
    invoice_number: string;
    period_start: string;
    period_end: string;
    total_paise: number;
    status: string;
  }>;
}

export interface SessionProfile {
  tenant_id: string;
  slug: string;
  spoken_brand_name: string;
  legal_business_name: string;
  industry_vertical: string;
  owner_mobile_e164: string;
  kyc_status: string;
  kyc_submitted?: boolean;
  dlt_entity_id?: string | null;
  a2p_declaration_ref: string | null;
  active_fact_version: number | null;
  wallet_balance_paise: number;
  user: {
    email: string | null;
    full_name: string | null;
    role: string;
  };
  plan: {
    slug: string;
    display_name: string;
    billing_mode: string;
    rate_per_minute_paise: number;
    voice_profile: {
      tts_engine?: string;
      voices?: Record<string, string>;
      pace?: number;
      emotion?: string;
      llm_model?: string;
      asr_model?: string;
    };
  };
}

export interface LeadItem {
  lead_id: string;
  phone_e164: string;
  customer_name: string | null;
  source: string | null;
  note: string | null;
  status: string;
  attempts: number;
  last_attempt_at: string | null;
  next_attempt_at: string;
  call_id: string | null;
  call_status: string | null;
  duration_seconds: number | null;
  created_at: string;
  agent_id?: string | null;
  direction?: string | null;
  outcome?: string | null;
  qualification_score?: number | null;
  summary_en?: string | null;
  next_action?: string | null;
  sentiment?: string | null;
  captured_slots?: Record<string, unknown>;
  dynamic_session_facts?: Record<string, unknown>;
}

export async function registerBusiness(
  payload: {
    business_name: string;
    legal_name?: string;
    owner_name: string;
    email: string;
    password: string;
    owner_mobile_e164: string;
    industry_vertical?: string;
  },
  fetchImpl: typeof fetch = fetch,
): Promise<{ access_token: string; tenant_id: string; slug: string; api_key?: string | null }> {
  const response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1/auth/register`, {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `Registration failed (HTTP ${response.status})`), response.status);
  }
  return (await response.json()) as { access_token: string; tenant_id: string; slug: string; api_key?: string | null };
}

export async function loginWithPassword(
  email: string,
  password: string,
  fetchImpl: typeof fetch = fetch,
): Promise<{ access_token: string; tenant_id: string }> {
  const response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1/auth/login`, {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email: email.trim(), password }),
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `Sign-in failed (HTTP ${response.status})`), response.status);
  }
  return (await response.json()) as { access_token: string; tenant_id: string };
}

export async function googleLoginLookup(
  email: string,
  sub: string,
  fullName?: string,
  fetchImpl: typeof fetch = fetch,
): Promise<{
  registered: boolean;
  email_conflict?: boolean;
  access_token?: string;
  tenant_id?: string;
  email?: string;
  full_name?: string;
}> {
  const secret = process.env.CUSTOMER_SESSION_SECRET?.trim() ?? "";
  const response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1/auth/google`, {
    method: "POST",
    cache: "no-store",
    redirect: "error",
    headers: {
      "Content-Type": "application/json",
      "X-Customer-Auth-Secret": secret,
    },
    body: JSON.stringify({ email: email.trim(), sub: sub.trim(), full_name: fullName?.trim() || null }),
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `Google sign-in failed (HTTP ${response.status})`), response.status);
  }
  return (await response.json()) as {
    registered: boolean;
    email_conflict?: boolean;
    access_token?: string;
    tenant_id?: string;
    email?: string;
    full_name?: string;
  };
}

export async function linkGoogleAccount(
  sub: string,
  email: string,
  token: string,
  fetchImpl: typeof fetch = fetch,
): Promise<{ linked: boolean; user_id: string; tenant_id: string; email: string }> {
  const secret = process.env.CUSTOMER_SESSION_SECRET?.trim() ?? "";
  const response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1/auth/google/link`, {
    method: "POST",
    cache: "no-store",
    redirect: "error",
    headers: {
      "Content-Type": "application/json",
      Authorization: `Bearer ${token}`,
      "X-Customer-Auth-Secret": secret,
    },
    body: JSON.stringify({ sub: sub.trim(), email: email.trim() }),
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `Google link failed (HTTP ${response.status})`), response.status);
  }
  return (await response.json()) as { linked: boolean; user_id: string; tenant_id: string; email: string };
}

export async function googleRegisterBusiness(
  payload: {
    email: string;
    sub: string;
    owner_name: string;
    business_name: string;
    legal_name?: string;
    owner_mobile_e164: string;
    industry_vertical?: string;
  },
  fetchImpl: typeof fetch = fetch,
): Promise<{ access_token: string; tenant_id: string; slug: string; api_key?: string | null }> {
  const secret = process.env.CUSTOMER_SESSION_SECRET?.trim() ?? "";
  const response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1/auth/google/register`, {
    method: "POST",
    cache: "no-store",
    redirect: "error",
    headers: {
      "Content-Type": "application/json",
      "X-Customer-Auth-Secret": secret,
    },
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(10000),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `Google registration failed (HTTP ${response.status})`), response.status);
  }
  return (await response.json()) as { access_token: string; tenant_id: string; slug: string; api_key?: string | null };
}

export async function exchangeApiKey(
  apiKey: string,
  fetchImpl: typeof fetch = fetch,
): Promise<{ access_token: string; tenant_id: string }> {
  const response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1/auth/session`, {
    method: "POST",
    cache: "no-store",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ api_key: apiKey.trim() }),
    signal: AbortSignal.timeout(8000),
  });
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `Authentication failed (HTTP ${response.status})`), response.status);
  }
  return (await response.json()) as { access_token: string; tenant_id: string };
}

export async function customerFetch<T>(
  path: string,
  init: RequestInit = {},
  options: { token?: string; fetchImpl?: typeof fetch } = {},
): Promise<T> {
  const token = options.token ?? (await getCustomerToken());
  if (!token) {
    throw new CustomerApiError("Not signed in to the business portal.", 401);
  }
  const fetchImpl = options.fetchImpl ?? fetch;
  let response: Response;
  try {
    response = await fetchImpl(`${gatewayBaseUrl()}/customer/v1${path}`, {
      ...init,
      cache: "no-store",
      headers: {
        ...(init.headers ?? {}),
        Authorization: `Bearer ${token}`,
      },
      signal: AbortSignal.timeout(10000),
    });
  } catch {
    throw new CustomerApiError("Cannot reach API gateway.");
  }
  if (!response.ok) {
    const body = (await response.json().catch(() => null)) as { detail?: unknown } | null;
    throw new CustomerApiError(detailText(body, `API gateway returned HTTP ${response.status}`), response.status);
  }
  return (await response.json()) as T;
}

export const getMe = () => customerFetch<SessionProfile>("/auth/me");

export const getRoiReport = (days = 30) => customerFetch<RoiReport>(`/roi?days=${days}`);

export const listCalls = async (status?: string, limit = 50) => {
  const query = new URLSearchParams({ limit: String(limit) });
  if (status) query.set("status", status);
  return (await customerFetch<{ calls: CustomerCallSummary[] }>(`/calls?${query}`)).calls;
};

export const getCallDetail = async (callId: string): Promise<CustomerCallDetail> => {
  const raw = await customerFetch<CustomerCallDetail>(`/calls/${encodeURIComponent(callId)}`);
  let entries = raw.transcript_redacted as unknown;
  if (typeof entries === "string") {
    try {
      entries = JSON.parse(entries);
    } catch {
      entries = [];
    }
  }
  let extraction = raw.structured_extraction as unknown;
  if (typeof extraction === "string") {
    try {
      extraction = JSON.parse(extraction);
    } catch {
      extraction = {};
    }
  }
  return {
    ...raw,
    detected_languages: Array.isArray(raw.detected_languages) ? raw.detected_languages : [],
    transcript_redacted: Array.isArray(entries) ? (entries as CustomerTranscriptEntry[]) : [],
    structured_extraction:
      extraction && typeof extraction === "object" && !Array.isArray(extraction)
        ? (extraction as Record<string, unknown>)
        : {},
    has_recording: Boolean(raw.has_recording ?? raw.recording_s3_uri),
  };
};

export const getVoiceCatalog = (agentId?: string) =>
  customerFetch<VoiceCatalogResponse>(
    agentId ? `/voices?agent_id=${encodeURIComponent(agentId)}` : "/voices",
  );

export const listAgents = async () =>
  (await customerFetch<{ agents: CustomerAgent[] }>("/agents")).agents;

export const getAgent = (agentId: string) =>
  customerFetch<CustomerAgent>(`/agents/${encodeURIComponent(agentId)}`);

export const quickSetupEmployee = (body: {
  job_mode: "INSTANT" | "INBOUND" | "BULK";
  employee_name: string;
  role_title: string;
  primary_language: "te-IN" | "hi-IN" | "en-IN";
  language_mode?: "STRICT" | "AUTO";
  gender: "male" | "female";
  prompt_summary: string;
  items?: Array<{ name: string; price_inr: number; duration_mins?: number; synonyms?: string[] }>;
  city?: string;
  state?: string;
  pincode?: string;
  website_url?: string | null;
  update_facts?: boolean;
}) =>
  customerFetch<{ agent: CustomerAgent; fact_graph: FactGraphVersion | null }>("/onboarding/quick-setup", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const submitKyc = (body: {
  entity_type: "INDIVIDUAL" | "BUSINESS";
  legal_business_name: string;
  tax_id: string;
  dlt_entity_id?: string | null;
  acceptable_use_accepted: boolean;
}) =>
  customerFetch<{ submitted: boolean; legal_business_name: string; dlt_entity_id?: string | null }>(
    "/compliance/kyc",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    },
  );

export const createAgent = (body: Record<string, unknown>) =>
  customerFetch<CustomerAgent>("/agents", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const createPresetAgent = (preset: string) =>
  customerFetch<CustomerAgent>("/agents/preset", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ preset }),
  });

export const updateAgent = (agentId: string, body: Record<string, unknown>) =>
  customerFetch<CustomerAgent>(`/agents/${encodeURIComponent(agentId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const deleteAgent = (agentId: string) =>
  customerFetch<{ agent_id: string; deleted: boolean; mode: string }>(
    `/agents/${encodeURIComponent(agentId)}`,
    { method: "DELETE" },
  );

export const listFactGraphs = async () =>
  (await customerFetch<{ fact_graphs: FactGraphVersion[] }>("/fact-graphs")).fact_graphs;

export const getKnowledgeReadiness = () =>
  customerFetch<KnowledgeReadiness>("/knowledge/readiness");

export const createManualFactGraph = (body: Record<string, unknown>) =>
  customerFetch<FactGraphVersion>("/fact-graphs/manual", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const ingestWebsiteUrl = (url: string) =>
  customerFetch<FactGraphVersion>("/fact-graphs/ingest-url", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ url }),
  });

export const listLeads = async () =>
  (await customerFetch<{ leads: LeadItem[] }>("/leads")).leads;

export const createLead = (body: {
  phone: string;
  name?: string;
  source?: string;
  note?: string;
  agent_id?: string;
}) =>
  customerFetch<{ lead_id: string; status: string; created: boolean; next_attempt_at: string }>("/leads", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const activateFactGraph = (id: string) =>
  customerFetch<{ fact_graph_id: string; status: string }>(`/fact-graphs/${encodeURIComponent(id)}/activate`, {
    method: "POST",
  });

export const listCampaigns = async () =>
  (await customerFetch<{ campaigns: CampaignItem[] }>("/campaigns")).campaigns;

export const createCampaign = (body: Record<string, unknown>) =>
  customerFetch<CampaignItem>("/campaigns", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const listCampaignLeads = async (campaignId: string) =>
  (await customerFetch<{ leads: LeadItem[] }>(`/campaigns/${encodeURIComponent(campaignId)}/leads`)).leads;

export const bulkUploadCampaignLeads = (
  campaignId: string,
  leads: Array<{ phone: string; name?: string; note?: string }>,
) =>
  customerFetch<{
    campaign_id: string;
    added: number;
    updated: number;
    invalid: Array<{ row: number; phone: string; error: string }>;
  }>(`/campaigns/${encodeURIComponent(campaignId)}/leads/bulk`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ leads }),
  });

export const updateCampaignStatus = (
  campaignId: string,
  status: "DRAFT" | "RUNNING" | "PAUSED",
  callingWindow?: "TRAI_09_21_IST" | "ANYTIME_24X7",
) =>
  customerFetch<{ campaign_id: string; status: string; calling_window?: string }>(
    `/campaigns/${encodeURIComponent(campaignId)}/status`,
    {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(callingWindow ? { status, calling_window: callingWindow } : { status }),
    },
  );

export interface NumberInventoryItem {
  number_id: string;
  e164_number: string;
  number_type: string;
  telecom_circle: string;
  provider?: string;
  sip_trunk_uri?: string;
  monthly_rental_cost_paise?: number;
  status: string;
  assigned_agent_id?: string | null;
  assigned_agent_name?: string | null;
}

export interface PoolDidItem {
  number_id: string;
  e164_number: string;
  number_type: string;
  telecom_circle: string;
  provider: string;
}

export interface ForwardingConfig {
  owner_mobile_e164?: string | null;
  carrier_operator?: string | null;
  forwarding_setup_method?: string | null;
  forwarding_verified?: boolean;
  forwarding_agent_id?: string | null;
  shared_ingress_did: string;
}

export interface ByocTrunkItem {
  trunk_id: string;
  name: string;
  provider: string;
  direction: string;
  sip_address: string;
  max_concurrent_channels: number;
  health_status: string;
  is_active: boolean;
  created_at: string;
}

export interface TelephonyOverview {
  numbers: NumberInventoryItem[];
  assigned_numbers: NumberInventoryItem[];
  available_pool: PoolDidItem[];
  forwarding: ForwardingConfig;
  byoc_trunks: ByocTrunkItem[];
}

export interface ForwardingDiagnostics {
  owner_mobile_e164: string | null;
  carrier_operator: string | null;
  forwarding_setup_method: string | null;
  forwarding_verified: boolean;
  forwarding_agent_id: string | null;
  forwarding_agent_name: string | null;
  shared_ingress_did: string | null;
  diverted_calls_total: number;
  diverted_calls_resolved: number;
  last_diverted_call_at: string | null;
  ready_to_receive: boolean;
}

export const listNumbers = async () =>
  (await customerFetch<{ numbers: NumberInventoryItem[] }>("/numbers")).numbers;

export const getTelephonyOverview = () => customerFetch<TelephonyOverview>("/numbers");

export const getForwardingDiagnostics = () =>
  customerFetch<ForwardingDiagnostics>("/numbers/forwarding-status");

export const claimPoolNumber = (body: { number_id: string; agent_id?: string | null }) =>
  customerFetch<NumberInventoryItem>("/numbers/claim", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const updateNumberAgent = (numberId: string, body: { agent_id: string | null }) =>
  customerFetch<NumberInventoryItem>(`/numbers/${encodeURIComponent(numberId)}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const releaseNumber = (numberId: string) =>
  customerFetch<{ released: boolean }>(`/numbers/${encodeURIComponent(numberId)}/release`, {
    method: "POST",
  });

export const configureForwarding = (body: {
  carrier_operator: string;
  forwarding_setup_method: string;
  agent_id?: string | null;
}) =>
  customerFetch<ForwardingConfig>("/numbers/forwarding", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const registerByocNumber = (body: {
  e164_number: string;
  provider: string;
  telecom_circle: string;
  sip_address: string;
  auth_username?: string | null;
  direction?: string;
  agent_id?: string | null;
}) =>
  customerFetch<Record<string, unknown>>("/numbers/byoc", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const listEscalations = async () =>
  (await customerFetch<{ escalations: EscalationItem[] }>("/escalations")).escalations;

/** What an owner's reply set off (apps/api-gateway/escalation_service.py, apply_owner_reply). */
export interface EscalationReplyResult {
  status: string;
  promoted_to_fact_graph: boolean;
  fact: {
    fact_graph_id: string;
    version_number: number;
    policy_key: string;
    value: boolean;
    languages: string[];
    replaced_existing_policy: boolean;
  } | null;
  fact_not_saved_reason: string | null;
  callback_scheduled: boolean;
  callback: {
    lead_id: string;
    campaign_id: string;
    next_attempt_at: string;
    calling_window: string;
  } | null;
  callback_not_scheduled_reason: string | null;
}

export const replyEscalation = (
  id: string,
  body: {
    owner_response_text: string;
    promote_to_fact_graph: boolean;
    schedule_callback?: boolean;
    fact_topic?: string;
  },
) =>
  customerFetch<EscalationReplyResult>(`/escalations/${encodeURIComponent(id)}/reply`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const listIntegrations = async () =>
  (await customerFetch<{ integrations: IntegrationItem[] }>("/integrations")).integrations;

export const connectIntegration = (body: {
  provider: string;
  webhook_secret?: string;
  config?: Record<string, unknown>;
}) =>
  customerFetch<IntegrationItem>("/integrations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const listWebhooks = async () =>
  (await customerFetch<{ webhooks: WebhookEndpointItem[] }>("/webhooks")).webhooks;

export const createWebhook = (body: { url: string; events: string[]; secret: string }) =>
  customerFetch<WebhookEndpointItem>("/webhooks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const deleteWebhook = (endpointId: string) =>
  customerFetch<{ disabled: boolean }>(`/webhooks/${encodeURIComponent(endpointId)}`, { method: "DELETE" });

export const listApiKeys = async () =>
  (await customerFetch<{ api_keys: ApiKeyItem[] }>("/api-keys")).api_keys;

export const createApiKey = (body: { name: string; scopes: string[] }) =>
  customerFetch<{ key_id: string; name: string; key: string; key_prefix: string }>("/api-keys", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const revokeApiKey = (keyId: string) =>
  customerFetch<{ revoked: boolean }>(`/api-keys/${encodeURIComponent(keyId)}/revoke`, { method: "POST" });

export const getBillingSummary = () => customerFetch<BillingSummary>("/billing");

export const createTopupOrder = (amountPaise: number) =>
  customerFetch<{ payment_id: string; order_id: string; amount_paise: number; receipt: string }>(
    "/billing/topup-order",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ amount_paise: amountPaise }),
    },
  );
