import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { PlanVoiceMenu } from "@/components/plan-voice-menu";
import { attempt, Badge, PageHead, Problem } from "@/components/ui";
import {
  assignTenantPlan,
  getBillingPlans,
  getLabOptions,
  getRateCards,
  getTenants,
  upsertBillingPlan,
} from "@/lib/backend";
import { dateTime, language, rupees } from "@/lib/format";
import type { BillingPlan, LabOptions, PlanVoiceMenuEntry } from "@/lib/types";

export const metadata: Metadata = { title: "Plans and voice" };
export const dynamic = "force-dynamic";

const FALLBACK_VOICES: Record<string, string[]> = {
  "te-IN": ["kavitha_te_conversation", "anushka", "manisha", "vidya"],
  "hi-IN": ["simran_hi_conversation", "anushka", "manisha", "vidya"],
  "en-IN": ["simran_en_conversation", "anushka", "manisha", "vidya"],
};

const FALLBACK_EMOTIONS = [
  { id: "WARM_FRIENDLY", label: "Warm & Friendly" },
  { id: "ENERGETIC_SALES", label: "Energetic sales" },
  { id: "CALM_PROFESSIONAL", label: "Calm & Professional" },
  { id: "EMPATHETIC_SUPPORT", label: "Empathetic Support" },
];

/** The plan's voice list from the form (components/plan-voice-menu.tsx); malformed means none. */
function voiceMenuFrom(form: FormData): PlanVoiceMenuEntry[] {
  try {
    const parsed: unknown = JSON.parse(String(form.get("voice_menu") ?? "[]"));
    return Array.isArray(parsed) ? (parsed as PlanVoiceMenuEntry[]) : [];
  } catch {
    return [];
  }
}

async function savePlanAction(form: FormData) {
  "use server";
  const slug = String(form.get("slug") ?? "").trim();
  const displayName = String(form.get("display_name") ?? "").trim();
  const rate = Number(form.get("rate_per_minute_paise"));
  if (!slug || !displayName || !Number.isInteger(rate) || rate <= 0 || rate % 2 !== 0) {
    redirect("/plans?error=Rate%20must%20be%20a%20positive%20even%20number%20of%20paise.");
  }
  const pace = Number(form.get("voice_pace") ?? 1.0);
  if (!Number.isFinite(pace) || pace < 0.75 || pace > 1.35) {
    redirect("/plans?error=Speaking%20speed%20must%20be%20between%200.75%20and%201.35.");
  }
  const rawBonus = form.get("signup_bonus_inr");
  let signupBonusPaise = 5000;
  if (rawBonus !== null && String(rawBonus).trim() !== "") {
    const bonusInr = Number(String(rawBonus).trim());
    if (!Number.isFinite(bonusInr) || bonusInr < 0 || bonusInr > 10_000_000) {
      redirect("/plans?error=Signup%20free%20credits%20must%20be%200%20or%20greater.");
    }
    signupBonusPaise = Math.round(bonusInr * 100);
  }
  let ok = false;
  let errMsg = "Could not save plan.";
  try {
    await upsertBillingPlan({
      slug,
      display_name: displayName,
      billing_mode: String(form.get("billing_mode") ?? "PREPAID_WALLET"),
      monthly_base_fee_paise: Math.max(0, Math.round(Number(form.get("monthly_base_fee_paise")) || 0)),
      rate_per_minute_paise: rate,
      included_minutes: Math.max(0, Math.round(Number(form.get("included_minutes")) || 0)),
      max_concurrent_calls: Math.max(1, Math.round(Number(form.get("max_concurrent_calls")) || 5)),
      max_agents: Math.max(1, Math.round(Number(form.get("max_agents")) || 3)),
      features: { signup_bonus_paise: signupBonusPaise },
      voice_profile: {
        tts_engine: String(form.get("voice_tts_engine") ?? "sarvam"),
        voices: {
          "te-IN": String(form.get("voice_te-IN") ?? "kavitha_te_conversation").trim(),
          "hi-IN": String(form.get("voice_hi-IN") ?? "simran_hi_conversation").trim(),
          "en-IN": String(form.get("voice_en-IN") ?? "simran_en_conversation").trim(),
        },
        voice_menu: voiceMenuFrom(form),
        pace: Number(pace.toFixed(2)),
        emotion: String(form.get("voice_emotion") ?? "WARM_FRIENDLY"),
        llm_model: String(form.get("voice_llm_model") ?? "gemini-3.5-flash"),
        asr_model: String(form.get("voice_asr_model") ?? "saaras:v3-realtime"),
        asr_language: String(form.get("voice_asr_language") ?? "auto"),
        redetect_language: true,
        silence_ms: Math.max(200, Math.min(2000, Math.round(Number(form.get("voice_silence_ms")) || 500))),
        barge_in: form.get("voice_barge_in") !== "false",
        adaptive_turns: form.get("voice_adaptive_turns") === "true",
        unified_voice: form.get("voice_unified_voice") === "true",
        ambient_sound: String(form.get("voice_ambient_sound") ?? "NONE"),
        ambient_volume: Math.max(0, Math.min(0.25, Number(form.get("voice_ambient_volume") ?? 0.08))),
        call_mode: (String(form.get("voice_call_mode") ?? "PIPELINE") === "GEMINI_LIVE"
          ? "GEMINI_LIVE"
          : "PIPELINE") as "PIPELINE" | "GEMINI_LIVE",
        gemini_live_voice: String(form.get("voice_gemini_live_voice") ?? "Aoede"),
      },
      is_active: true,
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/plans?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/plans");
  redirect(`/plans?saved=${encodeURIComponent(slug)}`);
}

async function assignPlanAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const planSlug = String(form.get("plan_slug") ?? "").trim();
  if (!tenantId || !planSlug) {
    redirect("/plans?error=Select%20both%20a%20tenant%20and%20a%20plan.");
  }
  let ok = false;
  let errMsg = "Could not assign plan.";
  try {
    await assignTenantPlan(tenantId, planSlug);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/plans?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/plans");
  revalidatePath("/tenants");
  redirect(`/plans?saved=${encodeURIComponent(`assigned:${planSlug}`)}`);
}

function voiceOptionsFor(options: LabOptions | null, lang: string): string[] {
  const engines = (options?.tts_engines ?? []).filter((e) => e.available);
  const collected = engines.flatMap((e) => (e.voices[lang] ?? []).map((v) => v.id));
  const unique = Array.from(new Set(collected));
  return unique.length > 0 ? unique : FALLBACK_VOICES[lang] ?? ["kavitha_te_conversation"];
}

export default async function PlansAndRateCardsPage({
  searchParams,
}: {
  searchParams: Promise<{ edit?: string; error?: string; saved?: string }>;
}) {
  const { edit, error, saved } = await searchParams;
  const [plansRes, cardsRes, tenantsRes, labRes] = await Promise.all([
    attempt(() => getBillingPlans()),
    attempt(() => getRateCards()),
    attempt(() => getTenants()),
    attempt(() => getLabOptions()),
  ]);

  const plans: BillingPlan[] = plansRes.data ?? [];
  const selectedPlan = plans.find((p) => p.slug === edit) ?? plans.find((p) => p.slug === "pilot-payg") ?? plans[0];
  const vp = selectedPlan?.voice_profile;
  const lab = labRes.data;
  const indiaLlmModels = (lab?.llm ?? []).map((m) => m.id);
  const llmChoices = indiaLlmModels.length > 0 ? indiaLlmModels : ["gemini-3.5-flash", "gemini-3.5-flash-lite"];
  const asrChoices = lab?.asr_models?.length ? lab.asr_models : ["saaras:v3-realtime", "saaras:v4"];
  const asrLangs = lab?.asr_languages?.length ? lab.asr_languages : ["auto", "te-IN", "hi-IN", "en-IN"];
  const emotionChoices = lab?.emotions?.length ? lab.emotions : FALLBACK_EMOTIONS;

  return (
    <>
      <PageHead
        title="Plans and voice"
        lead="Each plan's price, the voices its businesses can pick, and its default voice, model, speed and emotion. Every business on a plan gets these settings."
      />

      {error ? (
        <p className="notice" role="alert">
          <span>{error}</span>
        </p>
      ) : null}
      {saved ? (
        <p className="notice" style={{ borderColor: "var(--ok, #16a34a)" }}>
          <span>Saved configuration for <strong className="mono">{saved}</strong>.</span>
        </p>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>{selectedPlan ? `Edit plan: ${selectedPlan.display_name}` : "Add a plan"}</h2>
          {plans.length > 0 ? (
            <div className="row" style={{ gap: 6 }}>
              {plans.map((p) => (
                <Link
                  key={p.slug}
                  href={`/plans?edit=${encodeURIComponent(p.slug)}`}
                  className="btn btn-small"
                >
                  Edit {p.slug}
                </Link>
              ))}
            </div>
          ) : null}
        </div>
        <form className="stack" style={{ gap: 14 }} action={savePlanAction}>
          <div className="filters">
            <div className="field">
              <label htmlFor="slug">Plan slug</label>
              <input
                id="slug"
                name="slug"
                className="input mono"
                defaultValue={selectedPlan?.slug ?? "pilot-payg"}
                placeholder="pilot-payg"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="display_name">Display name</label>
              <input
                id="display_name"
                name="display_name"
                className="input"
                defaultValue={selectedPlan?.display_name ?? "Pilot Pay-As-You-Go"}
                required
              />
            </div>
            <div className="field">
              <label htmlFor="billing_mode">Billing mode</label>
              <select
                id="billing_mode"
                name="billing_mode"
                className="select"
                defaultValue={selectedPlan?.billing_mode ?? "PREPAID_WALLET"}
              >
                <option value="PREPAID_WALLET">PREPAID_WALLET</option>
                <option value="POSTPAID_ENTERPRISE">POSTPAID_ENTERPRISE</option>
              </select>
            </div>
            <div className="field">
              <label htmlFor="rate_per_minute_paise">Rate Paise / Min (Even)</label>
              <input
                id="rate_per_minute_paise"
                name="rate_per_minute_paise"
                type="number"
                step={2}
                min={100}
                defaultValue={selectedPlan?.rate_per_minute_paise ?? 600}
                className="input mono"
                required
              />
            </div>
            <div className="field">
              <label htmlFor="monthly_base_fee_paise">Monthly fee (paise)</label>
              <input
                id="monthly_base_fee_paise"
                name="monthly_base_fee_paise"
                type="number"
                min={0}
                defaultValue={selectedPlan?.monthly_base_fee_paise ?? 0}
                className="input mono"
              />
            </div>
            <div className="field">
              <label htmlFor="max_concurrent_calls">Max concurrency</label>
              <input
                id="max_concurrent_calls"
                name="max_concurrent_calls"
                type="number"
                min={1}
                defaultValue={selectedPlan?.max_concurrent_calls ?? 5}
                className="input mono"
              />
              {/* Kept as they are: the form has no field for them, and a save must not reset them. */}
              <input type="hidden" name="included_minutes" value={selectedPlan?.included_minutes ?? 0} />
              <input type="hidden" name="max_agents" value={selectedPlan?.max_agents ?? 3} />
            </div>
            <div className="field">
              <label htmlFor="signup_bonus_inr">Sign-up free credits (INR)</label>
              <input
                id="signup_bonus_inr"
                name="signup_bonus_inr"
                type="number"
                min={0}
                step={10}
                defaultValue={
                  typeof selectedPlan?.features?.signup_bonus_paise === "number"
                    ? Math.round(selectedPlan.features.signup_bonus_paise / 100)
                    : 50
                }
                className="input mono"
              />
            </div>
          </div>
          <p className="muted" style={{ fontSize: 13, marginTop: -6 }}>
            To add a plan, give it a new plan slug and display name, then save.
          </p>

          <div id="plan-voices" className="form-part">
            <PlanVoiceMenu
              key={selectedPlan?.slug ?? "new"}
              engines={lab?.tts_engines ?? []}
              initial={vp?.voice_menu ?? []}
            />
          </div>

          <div className="form-part">
            <h3>Default voice and call settings</h3>
            <p className="muted" style={{ fontSize: 13 }}>
              A new employee starts in the default voice for its language when that voice is on the list
              above, and otherwise in a listed voice of its gender.
            </p>
            <div className="filters">
              <div className="field">
                <label htmlFor="voice_llm_model">LLM Model (India)</label>
                <select
                  id="voice_llm_model"
                  name="voice_llm_model"
                  className="select mono"
                  defaultValue={vp?.llm_model ?? "gemini-3.5-flash"}
                >
                  {llmChoices.map((id) => (
                    <option key={id} value={id}>
                      {id}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_tts_engine">Default voice engine (India-hosted)</label>
                <select
                  id="voice_tts_engine"
                  name="voice_tts_engine"
                  className="select"
                  defaultValue={vp?.tts_engine ?? "sarvam"}
                >
                  {(lab?.tts_engines?.length
                    ? lab.tts_engines.filter((eng) => eng.india)
                    : [
                        { id: "sarvam", label: "Sarvam Bulbul v4 Flash", available: true },
                        { id: "sarvam_v3", label: "Sarvam Bulbul v3 (Multilingual)", available: true },
                        { id: "sarvam_clone", label: "Sarvam Cloned Voices", available: true },
                      ]
                  ).map((eng) => (
                    <option key={eng.id} value={eng.id}>
                      {eng.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_emotion">Emotion & Tone Style</label>
                <select
                  id="voice_emotion"
                  name="voice_emotion"
                  className="select"
                  defaultValue={vp?.emotion ?? "WARM_FRIENDLY"}
                >
                  {emotionChoices.map((em) => (
                    <option key={em.id} value={em.id}>
                      {em.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_pace">Speaking speed (0.75 to 1.35)</label>
                <input
                  id="voice_pace"
                  name="voice_pace"
                  type="number"
                  step={0.05}
                  min={0.75}
                  max={1.35}
                  defaultValue={vp?.pace ?? 1.0}
                  className="input mono"
                />
              </div>
              <div className="field">
                <label htmlFor="voice_asr_model">Speech-to-Text</label>
                <select
                  id="voice_asr_model"
                  name="voice_asr_model"
                  className="select mono"
                  defaultValue={vp?.asr_model ?? "saaras:v3-realtime"}
                >
                  {asrChoices.map((m) => (
                    <option key={m} value={m}>
                      {m}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_asr_language">Listening language</label>
                <select
                  id="voice_asr_language"
                  name="voice_asr_language"
                  className="select"
                  defaultValue={vp?.asr_language ?? "auto"}
                >
                  {asrLangs.map((code) => (
                    <option key={code} value={code}>
                      {language(code)}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="filters">
              {(["te-IN", "hi-IN", "en-IN"] as const).map((code) => {
                const choices = voiceOptionsFor(lab, code);
                const current = vp?.voices?.[code] ?? choices[0];
                const list = current && !choices.includes(current) ? [current, ...choices] : choices;
                return (
                  <div className="field" key={code}>
                    <label htmlFor={`voice_${code}`}>Default {language(code)} voice</label>
                    <select
                      id={`voice_${code}`}
                      name={`voice_${code}`}
                      className="select mono"
                      defaultValue={current}
                    >
                      {list.map((v) => (
                        <option key={v} value={v}>
                          {v}
                        </option>
                      ))}
                    </select>
                  </div>
                );
              })}
              <div className="field">
                <label htmlFor="voice_silence_ms">Silence window (ms)</label>
                <input
                  id="voice_silence_ms"
                  name="voice_silence_ms"
                  type="number"
                  step={50}
                  min={200}
                  max={2000}
                  defaultValue={vp?.silence_ms ?? 500}
                  className="input mono"
                />
              </div>
              <div className="field">
                <label htmlFor="voice_barge_in">Caller interruption</label>
                <select
                  id="voice_barge_in"
                  name="voice_barge_in"
                  className="select"
                  defaultValue={vp?.barge_in === false ? "false" : "true"}
                >
                  <option value="true">Enabled</option>
                  <option value="false">Disabled</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_adaptive_turns">Adaptive turn ending (Telugu / Hindi)</label>
                <select
                  id="voice_adaptive_turns"
                  name="voice_adaptive_turns"
                  className="select"
                  defaultValue={vp?.adaptive_turns === true ? "true" : "false"}
                >
                  <option value="false">Off: fixed silence window</option>
                  <option value="true">On: shorter after a finished question, longer mid-thought</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_unified_voice">Single-Voice Multilingual Lock</label>
                <select
                  id="voice_unified_voice"
                  name="voice_unified_voice"
                  className="select"
                  defaultValue={vp?.unified_voice ? "true" : "false"}
                >
                  <option value="false">Off: separate voice per language</option>
                  <option value="true">On: keep primary voice across te/hi/en</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_ambient_sound">Background sound</label>
                <select
                  id="voice_ambient_sound"
                  name="voice_ambient_sound"
                  className="select"
                  defaultValue={vp?.ambient_sound ?? "NONE"}
                >
                  <option value="NONE">Silent (No Background)</option>
                  <option value="OFFICE_AMBIENCE">Soft office room tone</option>
                  <option value="OFFICE_TYPING">Office + Subtle Typing</option>
                  <option value="CALL_CENTER_SOFT">Gentle workspace hum</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_ambient_volume">Background volume (0 to 0.25)</label>
                <input
                  id="voice_ambient_volume"
                  name="voice_ambient_volume"
                  type="number"
                  step={0.02}
                  min={0}
                  max={0.25}
                  defaultValue={vp?.ambient_volume ?? 0.08}
                  className="input mono"
                />
              </div>
              <div className="field">
                <label htmlFor="voice_call_mode">Call architecture</label>
                <select
                  id="voice_call_mode"
                  name="voice_call_mode"
                  className="select"
                  defaultValue={vp?.call_mode ?? "PIPELINE"}
                >
                  <option value="PIPELINE">Pipeline (Sarvam ASR + LLM + TTS)</option>
                  <option value="GEMINI_LIVE">Vertex Gemini Live Native Audio (asia-south1)</option>
                </select>
              </div>
              <div className="field">
                <label htmlFor="voice_gemini_live_voice">Gemini Live HD voice</label>
                <select
                  id="voice_gemini_live_voice"
                  name="voice_gemini_live_voice"
                  className="select"
                  defaultValue={vp?.gemini_live_voice ?? "Aoede"}
                >
                  {["Aoede", "Kore", "Puck", "Charon", "Fenrir", "Leda", "Orus", "Zephyr"].map((v) => (
                    <option key={v} value={v}>
                      {v}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          </div>
          <div className="row">
            <button className="btn btn-primary" type="submit">
              Save plan and its voices
            </button>
          </div>
        </form>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Move a business to a plan</h2>
        </div>
        <form className="filters" action={assignPlanAction}>
          <div className="field">
            <label htmlFor="assign_tenant">Tenant</label>
            <select id="assign_tenant" name="tenant_id" className="select" required>
              {(tenantsRes.data ?? []).map((t) => (
                <option key={t.tenant_id} value={t.tenant_id}>
                  {t.spoken_brand_name} ({t.slug})
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="assign_plan">Commercial plan</label>
            <select id="assign_plan" name="plan_slug" className="select" required>
              {plans.map((p) => (
                <option key={p.slug} value={p.slug}>
                  {p.display_name} ({rupees(p.rate_per_minute_paise)}/min)
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button className="btn btn-primary" type="submit">
              Assign plan
            </button>
          </div>
        </form>
      </section>

      {plansRes.error ? <Problem error={plansRes.error} /> : null}
      {plansRes.data ? (
        <section className="section">
          <div className="section-head">
            <h2>Plans and their voices</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Plan</th>
                  <th>Mode & Rate</th>
                  <th>Model & ASR</th>
                  <th>Voices (te / hi / en)</th>
                  <th>Speed &amp; Emotion</th>
                  <th>Free credits</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {plansRes.data.map((p) => (
                  <tr key={p.plan_id}>
                    <td>
                      <strong>{p.display_name}</strong>
                      <div className="mono muted">{p.slug}</div>
                    </td>
                    <td>
                      <div>{p.billing_mode}</div>
                      <div className="mono muted">
                        {rupees(p.rate_per_minute_paise)}/min ({rupees(p.pulse_cost_paise)}/30s)
                      </div>
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      <div>{p.voice_profile?.llm_model ?? "gemini-3.5-flash"}</div>
                      <div className="muted">
                        {p.voice_profile?.asr_model ?? "saaras:v3-realtime"} ({p.voice_profile?.silence_ms ?? 500} ms)
                      </div>
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      <div className="muted">
                        {p.voice_profile?.voice_menu?.length
                          ? `${p.voice_profile.voice_menu.length} voices to pick from`
                          : "Default Sarvam list"}{" "}
                        <Link href={`/plans?edit=${encodeURIComponent(p.slug)}#plan-voices`}>Choose voices</Link>
                      </div>
                      <div>te: {p.voice_profile?.voices?.["te-IN"] ?? "not set"}</div>
                      <div>hi: {p.voice_profile?.voices?.["hi-IN"] ?? "not set"}</div>
                      <div>en: {p.voice_profile?.voices?.["en-IN"] ?? "not set"}</div>
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      <div>{(p.voice_profile?.pace ?? 1.0).toFixed(2)}x</div>
                      <div className="muted">{p.voice_profile?.emotion ?? "WARM_FRIENDLY"}</div>
                    </td>
                    <td className="mono" style={{ fontSize: 12 }}>
                      {typeof p.features?.signup_bonus_paise === "number"
                        ? rupees(p.features.signup_bonus_paise)
                        : "₹50.00"}
                    </td>
                    <td>
                      <Badge tone={p.is_active ? "ok" : "neutral"}>
                        {p.is_active ? "Active" : "Inactive"}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {cardsRes.error ? <Problem error={cardsRes.error} /> : null}
      {cardsRes.data ? (
        <section className="section">
          <div className="section-head">
            <h2>Vendor rate cards</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Version</th>
                  <th>Effective</th>
                  <th>Active</th>
                  <th>Worker subpaise/s</th>
                  <th>LiveKit Subpaise/min</th>
                  <th>Notes</th>
                </tr>
              </thead>
              <tbody>
                {cardsRes.data.map((c) => (
                  <tr key={c.rate_card_version}>
                    <td className="mono">{c.rate_card_version}</td>
                    <td className="mono">{dateTime(c.effective_from)}</td>
                    <td>
                      <Badge tone={c.is_active ? "ok" : "neutral"}>
                        {c.is_active ? "Active" : "Archived"}
                      </Badge>
                    </td>
                    <td className="mono">{c.infra_worker_subpaise_per_sec}</td>
                    <td className="mono">{c.livekit_subpaise_per_min}</td>
                    <td>{c.notes ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </>
  );
}
