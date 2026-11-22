/** The shapes the gateway's admin plane and the worker's control routes return. */

export interface Engine {
  llm_model: string;
  asr_model: string;
  asr_language: string;
  redetect_language: boolean;
  silence_ms: number;
  /** Absent on calls made before interruption was built. */
  barge_in?: boolean;
  /** Absent on calls made before other voice engines could be chosen: those used Sarvam. */
  tts_engine?: string;
  tts_model: string;
  voices: Record<string, string>;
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

export interface Tenant {
  tenant_id: string;
  slug: string;
  spoken_brand_name: string;
  legal_business_name: string;
  industry_vertical: string;
  surface_tier: string;
  account_status: string;
  kyc_status: string;
  created_at: string;
  active_fact_version: number | null;
  calls: number;
  last_call_at: string | null;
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

export type TranscriptEntry = SpokenEntry | TurnEntry | EngineEntry | EndedEntry | InterruptedEntry;

export interface CallDetail extends Call {
  transcript: TranscriptEntry[];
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

export interface LabOptions {
  defaults: Engine;
  llm: LlmOption[];
  tts_engines: TtsEngineOption[];
  asr_models: string[];
  asr_languages: string[];
  languages: string[];
  /** True when the server can place a call to the business owner's mobile. */
  can_call_owner?: boolean;
  calls_in_progress: number;
  max_concurrent_calls: number;
}

export interface AskResult {
  model: string;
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
