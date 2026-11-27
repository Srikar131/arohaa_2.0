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
                  {agent.name} — {agent.role} ({language(agent.primary_language)})
                </option>
              ))}
            </select>
          </div>
        </>
      ) : null}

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

      <div className="field">
        <label htmlFor="call-tts">Voice engine</label>
        <select
          id="call-tts"
          className="select"
          value={ttsId}
          onChange={(event) => {
            const next = options.tts_engines.find((entry) => entry.id === event.target.value);
            if (!next) return;
            // Each engine has its own voices, so the choice starts again from its first ones.
            const voices =
              next.id === "sarvam"
                ? options.defaults.voices
                : Object.fromEntries(options.languages.map((code) => [code, next.voices[code]?.[0]?.id ?? ""]));
            set({ tts_engine: next.id, tts_model: next.model, voices });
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
          <small>Not processed in India. Allowed on your own test calls only, never on the phone line.</small>
        ) : null}
      </div>

      {options.languages.map((code) => (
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
      ))}
    </fieldset>
  );
}
