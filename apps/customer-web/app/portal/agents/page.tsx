import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { VoiceTextarea } from "@/components/mic-input";
import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { createAgent, createPresetAgent, getMe, listAgents, updateAgent } from "@/lib/customer-api";

export const dynamic = "force-dynamic";

const ROLE_CARDS = [
  {
    key: "OUTBOUND_SALES",
    title: "Outbound Sales / Bulk Caller",
    description: "Calls uploaded phone number lists, pitches your offerings, answers verified FAQs, and books demos.",
    badge: "Bulk Calling",
  },
  {
    key: "INBOUND_RECEPTIONIST",
    title: "24/7 Inbound Receptionist",
    description: "Answers incoming calls warmly, quotes verified prices/timings, and captures bookings.",
    badge: "Inbound",
  },
  {
    key: "SPEED_TO_LEAD",
    title: "Speed-to-Lead (<30s)",
    description: "Instantly dials new website, WhatsApp, or ad enquiries within seconds.",
    badge: "Fast Reply",
  },
  {
    key: "FOLLOW_UP",
    title: "Follow-Up Specialist",
    description: "Reaches back out to pending enquiries, clarifies details, and closes next steps.",
    badge: "Conversion",
  },
  {
    key: "APPOINTMENT_REMINDER",
    title: "Appointment Reminder",
    description: "Confirms upcoming visits and helps customers reschedule slots smoothly.",
    badge: "Retention",
  },
  {
    key: "FEEDBACK_RECOVERY",
    title: "Feedback & Recovery",
    description: "Checks in after service/visits to collect customer feedback.",
    badge: "Care",
  },
] as const;

const VERTICAL_PRESETS = [
  { key: "REAL_ESTATE", label: "Real Estate Concierge" },
  { key: "CLINICS_HOSPITALS", label: "Clinics & Hospitals Desk" },
  { key: "EDTECH_COACHING", label: "EdTech Admissions" },
  { key: "AUTOMOTIVE_DEALERSHIPS", label: "Automotive Test Drives" },
  { key: "SALONS_LOCAL_SERVICES", label: "Salons & Local Bookings" },
  { key: "B2B_SAAS_AGENCIES", label: "B2B SaaS Qualifier" },
] as const;

async function deployPresetAction(form: FormData) {
  "use server";
  const presetKey = String(form.get("preset") ?? form.get("vertical") ?? "").trim();
  let ok = false;
  let errMsg = "Could not add preset agent.";
  try {
    if (presetKey) {
      await createPresetAgent(presetKey);
      ok = true;
    }
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/agents");
  redirect("/portal/agents?saved=preset");
}

async function createAgentAction(form: FormData) {
  "use server";
  let ok = false;
  let errMsg = "Could not create agent.";
  try {
    await createAgent({
      name: String(form.get("name") ?? "").trim(),
      role: String(form.get("role") ?? "OUTBOUND_SALES"),
      vertical: String(form.get("vertical") ?? "GENERAL"),
      persona_name: String(form.get("persona_name") ?? "Sri").trim(),
      primary_language: String(form.get("primary_language") ?? "te-IN"),
      supported_languages: ["en-IN", "hi-IN", "te-IN"],
      system_instructions: String(form.get("system_instructions") ?? "").trim(),
      tools_enabled: ["capture_lead_details", "book_appointment", "schedule_callback"],
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/agents");
  redirect("/portal/agents?saved=created");
}

async function toggleAgentAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "");
  const nextActive = form.get("next_active") === "true";
  if (agentId) {
    await updateAgent(agentId, { is_active: nextActive });
  }
  revalidatePath("/portal/agents");
}

export default async function AgentsPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; saved?: string }>;
}) {
  const { error, saved } = await searchParams;
  const [loaded, meRes] = await Promise.all([tryLoad(() => listAgents()), tryLoad(() => getMe())]);
  const vp = meRes.data?.plan.voice_profile;
  const agents = loaded.data ?? [];

  return (
    <>
      <PageHeader
        title="Step 2: AI Agent Team"
        subtitle="Pick a calling role card (including Outbound Sales / Bulk Caller) or customize instructions with your microphone."
      >
        {agents.length > 0 ? (
          <Link className="btn btn-primary" href="/portal/voice-preview">
            Next: Step 3 — Listen &amp; Publish →
          </Link>
        ) : null}
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved ? (
        <p className="notice">Agent added to your team. Next, preview the voice &amp; script under Step 3.</p>
      ) : null}

      {meRes.data ? (
        <section className="card">
          <strong style={{ fontSize: 14 }}>
            Global Plan Voice &amp; Model Settings ({meRes.data.plan.display_name})
          </strong>
          <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>
            Model: <span className="mono">{vp?.llm_model ?? "gemini-3.5-flash"}</span> • Speed:{" "}
            <span className="mono">{(vp?.pace ?? 1.0).toFixed(2)}x</span> • Tone:{" "}
            <span className="mono">{vp?.emotion ?? "WARM_FRIENDLY"}</span> • Voices:{" "}
            <span className="mono">
              te={vp?.voices?.["te-IN"] ?? "default"}, hi={vp?.voices?.["hi-IN"] ?? "default"}, en=
              {vp?.voices?.["en-IN"] ?? "default"}
            </span>
          </p>
        </section>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Quick-Add Agent Role Cards</h2>
        <div className="kpi-grid">
          {ROLE_CARDS.map((card) => (
            <div key={card.key} className="card" style={{ marginBottom: 0 }}>
              <div className="row" style={{ justifyContent: "space-between", marginBottom: 6 }}>
                <strong style={{ fontSize: 14 }}>{card.title}</strong>
                <span className="badge">{card.badge}</span>
              </div>
              <p className="muted" style={{ fontSize: 13, margin: "0 0 10px" }}>
                {card.description}
              </p>
              <form action={deployPresetAction}>
                <input type="hidden" name="preset" value={card.key} />
                <button className="btn btn-primary" type="submit">
                  + Add {card.title}
                </button>
              </form>
            </div>
          ))}
        </div>
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Industry Templates</h2>
        <div className="row">
          {VERTICAL_PRESETS.map((preset) => (
            <form key={preset.key} action={deployPresetAction}>
              <input type="hidden" name="preset" value={preset.key} />
              <button className="btn" type="submit">
                + {preset.label}
              </button>
            </form>
          ))}
        </div>
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Create Custom AI Agent</h2>
        <form action={createAgentAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Agent Name</span>
              <input name="name" placeholder="Outbound Sales Executive" required />
            </label>
            <label className="field">
              <span>Voice Persona Name</span>
              <input name="persona_name" defaultValue="Arjun" required />
            </label>
            <label className="field">
              <span>Role</span>
              <select name="role" defaultValue="OUTBOUND_SALES">
                <option value="OUTBOUND_SALES">Outbound Sales / Bulk Caller</option>
                <option value="INBOUND_RECEPTIONIST">Inbound Receptionist</option>
                <option value="SPEED_TO_LEAD">Speed to Lead (&lt;30s)</option>
                <option value="FOLLOW_UP">Follow Up</option>
                <option value="APPOINTMENT_REMINDER">Appointment Reminder</option>
                <option value="FEEDBACK_RECOVERY">Feedback Recovery</option>
                <option value="CUSTOM">Custom</option>
              </select>
            </label>
            <label className="field">
              <span>Primary Language</span>
              <select name="primary_language" defaultValue="te-IN">
                <option value="te-IN">Telugu (te-IN)</option>
                <option value="hi-IN">Hindi (hi-IN)</option>
                <option value="en-IN">Indian English (en-IN)</option>
              </select>
            </label>
            <label className="field">
              <span>Vertical</span>
              <select name="vertical" defaultValue="GENERAL">
                {VERTICAL_PRESETS.map((p) => (
                  <option key={p.key} value={p.key}>
                    {p.label}
                  </option>
                ))}
                <option value="GENERAL">General Business</option>
              </select>
            </label>
          </div>
          <VoiceTextarea
            label="Spoken Style, Pitch & Instructions"
            name="system_instructions"
            rows={3}
            placeholder="Introduce our business warmly in Tenglish/Hinglish, share key packages from facts, and confirm a visit/demo slot."
            hint="Click Speak (Mic) to dictate your script or rules directly."
          />
          <div className="row" style={{ gap: 10 }}>
            <button className="btn btn-primary" type="submit">
              Add Agent to Team
            </button>
            {agents.length > 0 ? (
              <Link className="btn" href="/portal/voice-preview">
                Next: Step 3 — Listen &amp; Publish Voice →
              </Link>
            ) : null}
          </div>
        </form>
      </section>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {agents.length === 0 ? (
        <EmptyState
          title="No AI agents configured yet"
          detail="Click a role card above (such as Outbound Sales / Bulk Caller) or create a custom agent."
        />
      ) : null}

      {agents.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Role &amp; Vertical</th>
                <th>Persona &amp; Languages</th>
                <th>Status</th>
                <th>Actions</th>
              </tr>
            </thead>
            <tbody>
              {agents.map((agent) => (
                <tr key={agent.agent_id}>
                  <td>
                    <strong>{agent.name}</strong>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {agent.system_instructions.slice(0, 90)}
                    </div>
                  </td>
                  <td>
                    <div>{agent.role}</div>
                    <div className="muted" style={{ fontSize: 12 }}>
                      {agent.vertical}
                    </div>
                  </td>
                  <td>
                    <div>{agent.persona_name}</div>
                    <div className="mono muted" style={{ fontSize: 12 }}>
                      {agent.primary_language}
                    </div>
                  </td>
                  <td>
                    <StatusPill status={agent.is_active ? "ACTIVE" : "PAUSED"} />
                  </td>
                  <td>
                    <div className="row" style={{ gap: 8 }}>
                      <Link
                        className="btn"
                        href={`/portal/voice-preview?agent=${encodeURIComponent(agent.agent_id)}`}
                      >
                        Listen &amp; Publish
                      </Link>
                      <form action={toggleAgentAction}>
                        <input type="hidden" name="agent_id" value={agent.agent_id} />
                        <input type="hidden" name="next_active" value={agent.is_active ? "false" : "true"} />
                        <button className="btn" type="submit">
                          {agent.is_active ? "Pause" : "Activate"}
                        </button>
                      </form>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
