import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { createAgent, createPresetAgent, getMe, listAgents, updateAgent } from "@/lib/customer-api";

export const dynamic = "force-dynamic";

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
  const vertical = String(form.get("vertical") ?? "").trim();
  let ok = false;
  let errMsg = "Could not add preset agent.";
  try {
    if (vertical) {
      await createPresetAgent(vertical);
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
      role: String(form.get("role") ?? "SPEED_TO_LEAD"),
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

  return (
    <>
      <PageHeader
        title="AI Agent Team"
        subtitle="Configure your business agent persona and conversation goals. Voice, speed, emotion, and AI model are managed globally by your plan."
      />

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved ? (
        <p className="notice">Agent team updated.</p>
      ) : null}

      {meRes.data ? (
        <section className="card">
          <strong style={{ fontSize: 14 }}>
            Plan Voice & Model Profile ({meRes.data.plan.display_name})
          </strong>
          <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>
            Model: <span className="mono">{vp?.llm_model ?? "gemini-3.5-flash"}</span> • Speed:{" "}
            <span className="mono">{(vp?.pace ?? 1.0).toFixed(2)}x</span> • Tone:{" "}
            <span className="mono">{vp?.emotion ?? "WARM_FRIENDLY"}</span> • Voices:{" "}
            <span className="mono">
              te={vp?.voices?.["te-IN"] ?? "default"}, hi={vp?.voices?.["hi-IN"] ?? "default"}, en={vp?.voices?.["en-IN"] ?? "default"}
            </span>
          </p>
        </section>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>One-Click Industry Presets</h2>
        <div className="row">
          {VERTICAL_PRESETS.map((preset) => (
            <form key={preset.key} action={deployPresetAction}>
              <input type="hidden" name="vertical" value={preset.key} />
              <button className="btn" type="submit">
                + {preset.label}
              </button>
            </form>
          ))}
        </div>
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Create Custom Agent</h2>
        <form action={createAgentAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Agent Name</span>
              <input name="name" placeholder="Inbound Lead Qualifier" required />
            </label>
            <label className="field">
              <span>Voice Persona Name</span>
              <input name="persona_name" defaultValue="Divya" required />
            </label>
            <label className="field">
              <span>Role</span>
              <select name="role" defaultValue="SPEED_TO_LEAD">
                <option value="SPEED_TO_LEAD">Speed to Lead (&lt;30s)</option>
                <option value="INBOUND_RECEPTIONIST">Inbound Receptionist</option>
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
          <label className="field">
            <span>Spoken Style & Instructions</span>
            <textarea
              name="system_instructions"
              rows={2}
              placeholder="Speak warmly in everyday Tenglish/Hinglish. Qualify needs and book a slot."
            />
          </label>
          <div>
            <button className="btn btn-primary" type="submit">
              Add Agent to Team
            </button>
          </div>
        </form>
      </section>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {loaded.data && loaded.data.length === 0 ? (
        <EmptyState
          title="No AI agents configured yet"
          detail="Click one of the industry presets above or create a custom agent."
        />
      ) : null}

      {loaded.data && loaded.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Agent</th>
                <th>Role & Vertical</th>
                <th>Persona & Languages</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {loaded.data.map((agent) => (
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
                    <form action={toggleAgentAction}>
                      <input type="hidden" name="agent_id" value={agent.agent_id} />
                      <input type="hidden" name="next_active" value={agent.is_active ? "false" : "true"} />
                      <button className="btn" type="submit">
                        {agent.is_active ? "Pause" : "Activate"}
                      </button>
                    </form>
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
