/** The shapes the gateway's admin plane and the worker's control routes return. */

export interface Engine {
  llm_model: string;
  asr_model: string;
  asr_language: string;
  redetect_language: boolean;
  silence_ms: number;
  /** Absent on calls made before interruption was built. */
  barge_in?: boolean;
  adaptive_turns?: boolean;
  pace?: number;
  emotion?: string;
  /** Absent on calls made before other voice engines could be chosen: those used Sarvam. */
  tts_engine?: string;
  tts_model: string;
  voices: Record<string, string>;
  ambient_sound?: string;
  ambient_volume?: number;
  unified_voice?: boolean;
  call_mode?: "PIPELINE" | "GEMINI_LIVE";
  gemini_live_model?: string;
  gemini_live_voice?: string;
}

export interface Overview {
  hours: number;
  calls: number;
  in_progress: number;
  escalated: number;
  failed: number;
  seconds: number;
  turns: number;
  wait_p50_ms: number | null;
  wait_p95_ms: number | null;
  llm_p50_ms: number | null;
  llm_p95_ms: number | null;
  safe_script_turns: number;
  model_failed_turns: number;
  /** Questions waiting on a person, across all time, not only this range. */
  open_questions: number;
  total_tenants?: number;
  pending_kyc_tenants?: number;
  low_balance_tenants?: number;
  unassigned_dids?: number;
}

export interface Escalation {
  escalation_id: string;
  call_id: string;
  tenant: string;
  tenant_name: string;
  caller_language: string;
  caller_last4: string | null;
  question: string | null;
  intent_category: string;
  status: string;
  created_at: string;
  resolved_at: string | null;
  direction: string;
}

export interface Lead {
  lead_id: string;
  tenant: string;
  tenant_name: string;
  customer_name: string | null;
  phone_last4: string | null;
  source: string | null;
  note: string | null;
  status: string;
  attempts: number;
  created_at: string;
  last_attempt_at: string | null;
  next_attempt_at: string;
  call_id: string | null;
  call_status: string | null;
  duration_seconds: number | null;
  charged_amount_paise: number | null;
  /** From the lead's arrival to the last time it was rung. */
  seconds_to_call: number | null;
}

export interface TenantBase {
  tenant_id: string;
  slug: string;
  spoken_brand_name: string;
  legal_business_name: string;
  industry_vertical: string;
  surface_tier: string;
  account_status: string;
  kyc_status: string;
  a2p_declaration_ref?: string | null;
  dlt_entity_id?: string | null;
  owner_mobile_e164?: string | null;
  owner_last4?: string | null;
  agents_count?: number;
  open_escalations_count?: number;
  plan_slug?: string | null;
  plan_name?: string | null;
  billing_mode?: string | null;
  rate_per_minute_paise?: number | null;
  wallet_balance_paise?: number;
  created_at: string;
}

export interface Tenant extends TenantBase {
  active_fact_version: number | null;
  calls: number;
  last_call_at: string | null;
}

export interface TenantAgentSummary {
  agent_id: string;
  name: string;
  role: string;
  vertical: string;
  persona_name: string;
  primary_language: string;
  supported_languages: string[];
  voice_config: Record<string, unknown>;
  trigger_config?: {
    live_tools?: Array<Record<string, unknown>>;
    [key: string]: unknown;
  };
  llm_model?: string;
  system_instructions: string;
  tools_enabled: string[];
  is_active: boolean;
}

/** One AI employee on the AI employees page (apps/api-gateway/admin_store.py, agents). */
export interface EmployeeRow {
  agent_id: string;
  name: string;
  role: string;
  persona_name: string;
  primary_language: string;
  supported_languages: string[] | null;
  voice_config: Record<string, unknown> | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  /** Takes the business's incoming calls that name no employee. */
  default_incoming: boolean;
  /** Takes the business's outgoing calls that name no employee. */
  default_outgoing: boolean;
  tenant_id: string;
  tenant: string;
  tenant_name: string;
  account_status: string;
  answers_forwarded: boolean;
  active_fact_version: number | null;
  /** The business's phone lines set to this employee. */
  phone_lines: string[];
  campaigns_running: number;
  calls_30d: number;
  last_call_at: string | null;
  /** The middle of its calls' typical reply times over 30 days. */
  reply_ms_30d: number | null;
}

export interface Call {
  call_id: string;
  tenant: string;
  tenant_name: string;
  direction: "INBOUND" | "OUTBOUND" | "WEBRTC_SIM";
  call_status: string;
  route: string;
  started_at: string;
  ended_at: string | null;
  duration_seconds: number;
  detected_languages: string[];
  p50_turn_latency_ms: number | null;
  p95_turn_latency_ms: number | null;
  zero_guess_intercepts: number;
  reserved_pulses: number;
  billed_pulses: number;
  charged_amount_paise: number;
  settled_at: string | null;
  has_recording: boolean;
  caller_last4: string | null;
  engine: Engine | null;
  turns: number;
}

export interface TurnTimings {
  speech_end_to_transcript: number | null;
  transcript_to_llm_first_text: number | null;
  transcript_to_first_checked: number | null;
  transcript_to_first_audio: number | null;
  speech_end_to_first_audio: number | null;
  last_loud_frame_to_first_audio: number | null;
}

export interface Tokens {
  prompt: number | null;
  cached: number | null;
  output: number | null;
}

export interface SpokenEntry {
  speaker: "caller" | "agent";
  text: string;
  at_ms: number;
  turn?: number;
  language?: string;
  kind?: string;
}

export interface TurnEntry {
  speaker: "system";
  kind: "TURN";
  turn: number;
  at_ms: number;
  language: string;
  /** What speech-to-text reported, before the call chose its reply language. */
  asr_language?: string | null;
  /** The words before a repair changed them. Absent when nothing was repaired. */
  heard_raw?: string | null;
  caller_emotion?: string;
  tool_calls?: { name: string | null; ok: boolean | null; summary: string | null }[];
  model_output: string;
  kinds: string[];
  escalated: boolean;
  reasons: string[];
  llm_error: string | null;
  ms: TurnTimings;
  tokens: Tokens | null;
}

export interface EngineEntry {
  speaker: "system";
  kind: "ENGINE";
  at_ms: number;
  engine: Engine;
}

export interface EndedEntry {
  speaker: "system";
  kind: "ENDED";
  at_ms: number;
  reason: string;
}

export interface InterruptedEntry {
  speaker: "system";
  kind: "INTERRUPTED";
  turn: number;
  at_ms: number;
}

export interface ErrorEntry {
  speaker: "system";
  kind: "ERROR";
  text: string;
  at_ms?: number;
}

export type TranscriptEntry = SpokenEntry | TurnEntry | EngineEntry | EndedEntry | InterruptedEntry | ErrorEntry;

export interface BusinessCallSummary {
  tenant_id: string;
  slug: string;
  spoken_brand_name: string;
  plan_name: string;
  total_calls: number;
  inbound_calls: number;
  outbound_calls: number;
  total_seconds: number;
  resolved_calls: number;
  failed_calls: number;
  last_call_at: string | null;
}

export interface CallCogsDetail {
  call_duration_seconds: number;
  billed_pulses: number;
  retail_revenue_paise: number;
  telco_cost_subpaise: number;
  asr_cost_subpaise: number;
  llm_cost_subpaise: number;
  tts_cost_subpaise: number;
  infra_cost_subpaise: number;
  whatsapp_cost_subpaise: number;
  total_cogs_subpaise: number;
  telco_pulses: number;
  asr_audio_seconds: number;
  asr_speech_seconds: number;
  llm_input_tokens_uncached: number;
  llm_input_tokens_cached: number;
  llm_output_tokens: number;
  llm_model_id: string;
  tts_characters: number;
  tts_provider: string;
  infra_worker_seconds: number;
  rate_card_version: string;
  gross_margin_percentage: number;
  created_at: string;
}

export interface CallDetail extends Call {
  transcript: TranscriptEntry[];
  cogs?: CallCogsDetail | null;
}

export interface SystemLogEntry {
  id: string;
  seq: number;
  ts: string;
  source: "voice-worker" | "api-gateway" | "audit";
  level: string;
  logger: string;
  message: string;
  fields?: Record<string, unknown>;
}

export interface SystemLogsResponse {
  logs: SystemLogEntry[];
  worker_reachable: boolean;
}

export interface VoiceOption {
  id: string;
  name: string;
  note: string;
}

export interface TtsEngineOption {
  id: string;
  label: string;
  model: string;
  /** False when the vendor's endpoint does not keep the text in India. */
  india: boolean;
  available: boolean;
  reason: string | null;
  voices: Record<string, VoiceOption[]>;
}

export interface LlmOption {
  id: string;
  vendor: string;
  india: boolean;
  available: boolean;
  reason: string | null;
}

export interface EmotionOption {
  id: string;
  label: string;
  description: string;
}

export interface AmbientPresetOption {
  id: string;
  label: string;
  description: string;
}

export interface GeminiLiveOptions {
  available: boolean;
  models: string[];
  voices: string[];
  india: boolean;
}

export interface LabOptions {
  defaults: Engine;
  llm: LlmOption[];
  tts_engines: TtsEngineOption[];
  asr_models: string[];
  asr_languages: string[];
  languages: string[];
  emotions?: EmotionOption[];
  pace_range?: { min: number; max: number; step: number; default: number };
  ambient_presets?: AmbientPresetOption[];
  ambient_volume_range?: { min: number; max: number; step: number; default: number };
  call_modes?: Array<"PIPELINE" | "GEMINI_LIVE">;
  gemini_live?: GeminiLiveOptions;
  /** True when the server can place a call to the business owner's mobile. */
  can_call_owner?: boolean;
  calls_in_progress: number;
  max_concurrent_calls: number;
}

export interface AskResult {
  model: string;
  guardrail_mode?: "CONVERSATIONAL_GROUNDED" | "STRICT_TEMPLATE";
  spoken: { kind: string; text: string }[];
  model_output: string;
  escalated: boolean;
  reasons: string[];
  llm_error: string | null;
  ms: { first_text: number | null; first_checked: number | null; total: number | null };
  tokens: Tokens | null;
}

export interface StartedCall {
  livekit_url: string;
  token: string;
  room: string;
  call_id: string | null;
  tenant: string;
  engine: Engine;
}

export interface FinOpsPnl {
  window_days: number;
  summary: {
    total_calls: number;
    total_seconds: number;
    total_pulses: number;
    total_revenue_paise: number;
    total_cogs_subpaise: number;
    total_cogs_paise_approx: number;
    gross_profit_paise_approx: number;
    gross_margin_pct: number;
    layers_subpaise: {
      telco: number;
      asr: number;
      llm: number;
      tts: number;
      infra: number;
      whatsapp: number;
    };
  };
  by_tenant: Array<{
    tenant_id: string;
    legal_business_name: string;
    spoken_brand_name: string;
    plan_slug: string | null;
    rate_per_minute_paise: number | null;
    calls: number;
    total_seconds: number;
    revenue_paise: number;
    cogs_subpaise: number;
    gross_profit_paise: number;
    gross_margin_pct: number;
  }>;
  by_llm_model: Array<{ llm_model_id: string; calls: number; llm_cost_subpaise: number }>;
}

export interface FinOpsCallCogs {
  call_id: string;
  tenant_id: string;
  call_duration_seconds: number;
  billed_pulses: number;
  retail_revenue_paise: number;
  telco_cost_subpaise: number;
  asr_cost_subpaise: number;
  llm_cost_subpaise: number;
  tts_cost_subpaise: number;
  infra_cost_subpaise: number;
  whatsapp_cost_subpaise: number;
  total_cogs_subpaise: number;
  llm_model_id: string;
  tts_provider: string;
  rate_card_version: string;
  gross_margin_percentage: number;
  created_at: string;
}

export interface FinOpsAlert {
  call_id: string;
  tenant_id: string;
  spoken_brand_name: string;
  call_duration_seconds: number;
  retail_revenue_paise: number;
  total_cogs_subpaise: number;
  gross_margin_percentage: number;
  llm_model_id: string;
  tts_provider: string;
  created_at: string;
}

export interface VendorRateCard {
  rate_card_version: string;
  effective_from: string;
  is_active: boolean;
  telco_rates_subpaise: Record<string, number>;
  asr_rates_subpaise_per_sec: Record<string, number>;
  llm_rates_subpaise_per_1m: Record<string, Record<string, number>>;
  tts_rates_subpaise_per_char: Record<string, number>;
  infra_worker_subpaise_per_sec: number;
  livekit_subpaise_per_min: number;
  whatsapp_rates_subpaise: Record<string, number>;
  storage_subpaise_per_mb_month: number;
  notes: string | null;
}

/** One voice a plan offers its businesses (apps/api-gateway/plan_voices.py). */
export interface PlanVoiceMenuEntry {
  engine: string;
  id: string;
  name: string;
  style?: string;
  gender?: string;
  /** The languages the voice is listed for. */
  languages: string[];
  clone?: boolean;
}

export interface PlanVoiceProfile {
  tts_engine: string;
  voices: Record<string, string>;
  /** The voices businesses on the plan may pick. Absent or empty: the default Sarvam list. */
  voice_menu?: PlanVoiceMenuEntry[];
  pace: number;
  emotion: string;
  llm_model: string;
  asr_model: string;
  asr_language: string;
  redetect_language?: boolean;
  silence_ms: number;
  barge_in: boolean;
  adaptive_turns?: boolean;
  ambient_sound?: string;
  ambient_volume?: number;
  unified_voice?: boolean;
  call_mode?: "PIPELINE" | "GEMINI_LIVE";
  gemini_live_model?: string;
  gemini_live_voice?: string;
}

export interface BillingPlan {
  plan_id: string;
  slug: string;
  display_name: string;
  billing_mode: "PREPAID_WALLET" | "POSTPAID_ENTERPRISE";
  monthly_base_fee_paise: number;
  rate_per_minute_paise: number;
  pulse_cost_paise: number;
  included_minutes: number;
  max_concurrent_calls: number;
  max_agents: number;
  features: Record<string, unknown>;
  voice_profile?: PlanVoiceProfile;
  is_active: boolean;
}

export interface SipTrunk {
  trunk_id: string;
  name: string;
  provider: string;
  direction: string;
  sip_address: string;
  livekit_trunk_id: string | null;
  max_concurrent_channels: number;
  max_cps: number;
  cost_per_minute_subpaise: number;
  priority: number;
  tenant_id: string | null;
  is_active: boolean;
  health_status: string;
}

export interface DidNumber {
  number_id: string;
  e164_number: string;
  number_type: string;
  telecom_circle: string;
  provider: string;
  sip_trunk_uri: string;
  max_concurrent_channels: number;
  monthly_rental_cost_paise: number;
  assigned_tenant_id: string | null;
  assigned_tenant_name: string | null;
  status: string;
  a2p_declaration_ref: string | null;
}

export interface TenantDetail {
  tenant: TenantBase & {
    owner_email?: string | null;
    owner_name?: string | null;
    fallback_human_e164?: string | null;
    carrier_operator?: string | null;
    forwarding_setup_method?: string | null;
    forwarding_verified?: boolean;
    pulse_cost_paise?: number | null;
  };
  cogs_30d: {
    calls: number;
    revenue_paise: number;
    cogs_subpaise: number;
    gross_margin_pct: number;
  };
  agents: Array<TenantAgentSummary & { created_at?: string }>;
  active_fact_graph: {
    fact_graph_id: string;
    version_number: number;
    status: string;
    entity_price_map: Record<string, unknown>;
    policy_claim_map: Record<string, unknown>;
    hours_map: Record<string, unknown>;
    strict_bargaining_policy: string;
    max_discount_pct: number;
    created_at: string;
  } | null;
  assigned_numbers: Array<{
    number_id: string;
    e164_number: string;
    number_type: string;
    telecom_circle: string;
    provider: string;
    monthly_rental_cost_paise: number;
    status: string;
    assigned_agent_id: string | null;
  }>;
  available_dids: Array<{
    number_id: string;
    e164_number: string;
    number_type: string;
    telecom_circle: string;
    provider: string;
    monthly_rental_cost_paise: number;
  }>;
  campaigns: Array<{
    campaign_id: string;
    name: string;
    call_category: string;
    trai_route: string;
    status: string;
    calling_window: string | null;
    lead_count: number;
    answered_count: number;
    created_at: string;
  }>;
  recent_calls: Call[];
  open_escalations: Escalation[];
  recent_ledger: Array<{
    entry_id: string;
    reference_type: string;
    debit_account: string;
    credit_account: string;
    amount_paise: number;
    balance_after_paise: number;
    metadata: Record<string, unknown>;
    created_at: string;
  }>;
  kyc_submission: {
    metadata: Record<string, unknown>;
    created_at: string;
  } | null;
}
