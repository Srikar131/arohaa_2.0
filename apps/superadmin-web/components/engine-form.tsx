"use client";

import { language } from "@/lib/format";
import type { Engine, LabOptions, Tenant, TenantAgentSummary } from "@/lib/types";

export interface CallChoice {
  tenant: string;
  agentId?: string;
  engine: Engine;
}

/** The settings of a test call: which business/agent answers, and which engines it runs on. */
export function EngineForm({
  options,
  tenants,
  agents = [],
  loadingAgents = false,
  showBusiness = true,
  value,
  onChange,
  onSelectAgent,
  disabled,
}: {
  options: LabOptions;
  tenants: Tenant[];
  agents?: TenantAgentSummary[];
  loadingAgents?: boolean;
  showBusiness?: boolean;
  value: CallChoice;
  onChange: (next: CallChoice) => void;
  onSelectAgent?: (agentId: string) => void;
  disabled: boolean;
}) {
  const engine = value.engine;
  const ttsId = engine.tts_engine ?? "sarvam";
  const tts = options.tts_engines.find((entry) => entry.id === ttsId);
  const callMode = engine.call_mode ?? "PIPELINE";
  const unifiedVoice = Boolean(engine.unified_voice);
  const set = (change: Partial<Engine>) => onChange({ ...value, engine: { ...engine, ...change } });
  return (
    <fieldset className="stack" disabled={disabled} style={{ border: 0, padding: 0, margin: 0, minWidth: 0 }}>
      {showBusiness ? (
        <>
          <div className="field">
            <label htmlFor="call-tenant">Business</label>
            <select
              id="call-tenant"
              className="select"
              value={value.tenant}
              onChange={(event) => onChange({ ...value, tenant: event.target.value, agentId: "" })}
            >
              {tenants.map((tenant) => (
                <option key={tenant.slug} value={tenant.slug} disabled={tenant.active_fact_version === null}>
                  {tenant.spoken_brand_name}
                  {tenant.active_fact_version === null ? " (no fact list)" : ` (facts v${tenant.active_fact_version})`}
                </option>
              ))}
            </select>
          </div>

          <div className="field">
            <label htmlFor="call-agent">
              AI Agent {loadingAgents ? <span className="faint">(loading…)</span> : null}
            </label>
            <select
              id="call-agent"
              className="select"
              value={value.agentId ?? ""}
              onChange={(event) => {
                const nextId = event.target.value;
                if (onSelectAgent) {
                  onSelectAgent(nextId);
                } else {
                  onChange({ ...value, agentId: nextId });
                }
              }}
            >
              <option value="">Auto (most recently updated agent)</option>
              {agents.map((agent) => (
                <option key={agent.agent_id} value={agent.agent_id}>
                  {agent.name}, {agent.role} ({language(agent.primary_language)})
                </option>
              ))}
            </select>
          </div>
        </>
      ) : null}

      <div className="field">
        <label htmlFor="call-engine-mode">Voice architecture mode</label>
        <select
          id="call-engine-mode"
          className="select"
          value={callMode}
          onChange={(event) =>
            set({ call_mode: event.target.value as "PIPELINE" | "GEMINI_LIVE" })
          }
        >
          <option value="PIPELINE">Pipeline (Sarvam ASR + Grounded Gemini LLM + Streaming TTS)</option>
          <option value="GEMINI_LIVE" disabled={options.gemini_live?.available === false}>
            Vertex Gemini Live Native Audio (asia-south1){options.gemini_live?.available === false ? " (Vertex credentials missing)" : ""}
          </option>
        </select>
      </div>

      {callMode === "GEMINI_LIVE" ? (
        <div className="grid-2" style={{ gap: 10 }}>
          <div className="field">
            <label htmlFor="call-live-model">Gemini Live model (Mumbai asia-south1)</label>
            <select
              id="call-live-model"
              className="select mono"
              value={engine.gemini_live_model ?? options.gemini_live?.models?.[0] ?? "gemini-live-2.5-flash-native-audio"}
              onChange={(event) => set({ gemini_live_model: event.target.value })}
            >
              {(options.gemini_live?.models ?? ["gemini-live-2.5-flash-native-audio"]).map((m) => (
                <option key={m} value={m}>
                  {m}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="call-live-voice">Gemini Live HD voice</label>
            <select
              id="call-live-voice"
              className="select"
              value={engine.gemini_live_voice ?? "Aoede"}
              onChange={(event) => set({ gemini_live_voice: event.target.value })}
            >
              {(options.gemini_live?.voices ?? ["Aoede", "Kore", "Puck", "Charon", "Fenrir", "Leda", "Orus", "Zephyr"]).map((v) => (
                <option key={v} value={v}>
                  {v}
                </option>
              ))}
            </select>
          </div>
        </div>
      ) : (
        <>
          <div className="field">
            <label htmlFor="call-model">Model</label>
            <select id="call-model" className="select mono" value={engine.llm_model} onChange={(event) => set({ llm_model: event.target.value })}>
              {options.llm.map((model) => (
                <option key={model.id} value={model.id} disabled={!model.available}>
                  {model.id}
                  {model.available ? "" : " (not set up)"}
                </option>
              ))}
            </select>
          </div>

          <div className="grid-2" style={{ gap: 10, gridTemplateColumns: "minmax(0, 1.5fr) minmax(0, 1fr)" }}>
            <div className="field">
              <label htmlFor="call-asr">Speech to text</label>
              <select id="call-asr" className="select mono" value={engine.asr_model} onChange={(event) => set({ asr_model: event.target.value })}>
                {options.asr_models.map((model) => (
                  <option key={model} value={model}>
                    {model}
                  </option>
                ))}
              </select>
            </div>
            <div className="field">
              <label htmlFor="call-language">Listen for</label>
              <select
                id="call-language"
                className="select"
                value={engine.asr_language}
                onChange={(event) => set({ asr_language: event.target.value })}
              >
                {options.asr_languages.map((code) => (
                  <option key={code} value={code}>
                    {language(code)}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {engine.asr_language === "auto" ? (
            <label className="check">
              <input
                type="checkbox"
                checked={engine.redetect_language}
                onChange={(event) => set({ redetect_language: event.target.checked })}
              />
              Detect the language again after every sentence
            </label>
          ) : null}

          <div className="field">
            <label htmlFor="call-silence">Silence that ends the caller&apos;s turn</label>
            <div className="row" style={{ flexWrap: "nowrap" }}>
              <input
                id="call-silence"
                type="range"
                min={200}
                max={1200}
                step={50}
                value={engine.silence_ms}
                onChange={(event) => set({ silence_ms: Number(event.target.value) })}
                style={{ flex: 1, accentColor: "var(--accent)" }}
              />
              <span className="mono" style={{ width: 62, textAlign: "right" }}>
                {engine.silence_ms} ms
              </span>
            </div>
            <small>Shorter answers sooner but may cut the caller off mid-sentence.</small>
          </div>
        </>
      )}

      <label className="check">
        <input
          type="checkbox"
          checked={engine.barge_in !== false}
          onChange={(event) => set({ barge_in: event.target.checked })}
        />
        Let the caller interrupt the agent
      </label>

      <div className="grid-2" style={{ gap: 10 }}>
        <div className="field">
          <label htmlFor="call-pace">Speaking speed</label>
          <div className="row" style={{ flexWrap: "nowrap" }}>
            <input
              id="call-pace"
              type="range"
              min={options.pace_range?.min ?? 0.75}
              max={options.pace_range?.max ?? 1.35}
              step={options.pace_range?.step ?? 0.05}
              value={engine.pace ?? 1.0}
              onChange={(event) => set({ pace: Number(event.target.value) })}
              style={{ flex: 1, accentColor: "var(--accent)" }}
            />
            <span className="mono" style={{ width: 48, textAlign: "right" }}>
              {(engine.pace ?? 1.0).toFixed(2)}x
            </span>
          </div>
        </div>
        <div className="field">
          <label htmlFor="call-emotion">Tone / emotion</label>
          <select
            id="call-emotion"
            className="select"
            value={engine.emotion ?? "WARM_FRIENDLY"}
            onChange={(event) => set({ emotion: event.target.value })}
          >
            {(options.emotions ?? [{ id: "WARM_FRIENDLY", label: "Warm & Friendly", description: "" }]).map((em) => (
              <option key={em.id} value={em.id}>
                {em.label}
              </option>
            ))}
          </select>
        </div>
      </div>

      {callMode === "PIPELINE" ? (
        <>
          <div className="field">
            <label htmlFor="call-tts">Voice engine</label>
            <select
              id="call-tts"
              className="select"
              value={ttsId}
              onChange={(event) => {
                const next = options.tts_engines.find((entry) => entry.id === event.target.value);
                if (!next) return;
                const voices =
                  next.id === "sarvam"
                    ? options.defaults.voices
                    : Object.fromEntries(options.languages.map((code) => [code, next.voices[code]?.[0]?.id ?? ""]));
                const autoUnified = ["sarvam_v3", "sarvam_clone", "cartesia", "elevenlabs"].includes(next.id);
                set({ tts_engine: next.id, tts_model: next.model, voices, unified_voice: autoUnified });
              }}
            >
              {options.tts_engines.map((entry) => (
                <option key={entry.id} value={entry.id} disabled={!entry.available}>
                  {entry.label}
                  {entry.available ? "" : " (not available)"}
                </option>
              ))}
            </select>
            {tts && !tts.india ? (
              <small>Processed outside India (enabled for Voice Lab and live phone calls).</small>
            ) : null}
          </div>

          <label className="check">
            <input
              type="checkbox"
              checked={unifiedVoice}
              onChange={(event) => {
                const nextUnified = event.target.checked;
                if (nextUnified) {
                  const anchor = engine.voices[options.languages[0] ?? "te-IN"] ?? "";
                  const unifiedMap = Object.fromEntries(options.languages.map((c) => [c, anchor]));
                  set({ unified_voice: true, voices: unifiedMap });
                } else {
                  set({ unified_voice: false });
                }
              }}
            />
            Use one consistent voice across all languages (multilingual lock)
          </label>

          {unifiedVoice ? (
            <div className="field">
              <label htmlFor="call-voice-unified">Single multilingual voice (te / hi / en)</label>
              <select
                id="call-voice-unified"
                className="select"
                value={engine.voices[options.languages[0] ?? "te-IN"] ?? ""}
                onChange={(event) => {
                  const v = event.target.value;
                  set({ voices: Object.fromEntries(options.languages.map((c) => [c, v])) });
                }}
              >
                {(tts?.voices[options.languages[0] ?? "te-IN"] ?? []).map((voice) => (
                  <option key={voice.id} value={voice.id}>
                    {voice.name}
                    {voice.note ? ` (${voice.note})` : ""}
                  </option>
                ))}
              </select>
            </div>
          ) : (
            options.languages.map((code) => (
              <div className="field" key={code}>
                <label htmlFor={`call-voice-${code}`}>{language(code)} voice</label>
                <select
                  id={`call-voice-${code}`}
                  className="select"
                  value={engine.voices[code] ?? ""}
                  onChange={(event) => set({ voices: { ...engine.voices, [code]: event.target.value } })}
                >
                  {(tts?.voices[code] ?? []).map((voice) => (
                    <option key={voice.id} value={voice.id}>
                      {voice.name}
                      {voice.note ? ` (${voice.note})` : ""}
                    </option>
                  ))}
                </select>
              </div>
            ))
          )}
        </>
      ) : null}

      <div className="grid-2" style={{ gap: 10 }}>
        <div className="field">
          <label htmlFor="call-ambient">Background ambient noise</label>
          <select
            id="call-ambient"
            className="select"
            value={engine.ambient_sound ?? "NONE"}
            onChange={(event) => set({ ambient_sound: event.target.value })}
          >
            {(
              options.ambient_presets ?? [
                { id: "NONE", label: "Silent (No Background)", description: "" },
                { id: "OFFICE_AMBIENCE", label: "Soft office room tone", description: "" },
                { id: "OFFICE_TYPING", label: "Office + Subtle Typing", description: "" },
                { id: "CALL_CENTER_SOFT", label: "Gentle workspace hum", description: "" },
              ]
            ).map((p) => (
              <option key={p.id} value={p.id}>
                {p.label}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="call-ambient-vol">
            Ambient level ({Math.round((engine.ambient_volume ?? 0.08) * 100)}%)
          </label>
          <input
            id="call-ambient-vol"
            type="range"
            min={options.ambient_volume_range?.min ?? 0}
            max={options.ambient_volume_range?.max ?? 0.25}
            step={options.ambient_volume_range?.step ?? 0.01}
            value={engine.ambient_volume ?? 0.08}
            disabled={(engine.ambient_sound ?? "NONE") === "NONE"}
            onChange={(event) => set({ ambient_volume: Number(event.target.value) })}
            style={{ width: "100%", accentColor: "var(--accent)", marginTop: 8 }}
          />
        </div>
      </div>
    </fieldset>
  );
}
