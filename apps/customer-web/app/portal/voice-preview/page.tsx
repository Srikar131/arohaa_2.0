import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { VoicePreviewClient } from "@/components/voice-preview";
import { getMe, listAgents, updateAgent } from "@/lib/customer-api";

export const dynamic = "force-dynamic";

async function publishAgentAction(form: FormData) {
  "use server";
  const agentId = String(form.get("agent_id") ?? "").trim();
  if (!agentId) {
    redirect("/portal/voice-preview?error=Select%20an%20agent%20to%20publish.");
  }
  await updateAgent(agentId, { is_active: true });
  revalidatePath("/portal/voice-preview");
  revalidatePath("/portal/agents");
  redirect(`/portal/voice-preview?agent=${encodeURIComponent(agentId)}&published=1`);
}

export default async function VoicePreviewPage({
  searchParams,
}: {
  searchParams: Promise<{ agent?: string; published?: string; error?: string }>;
}) {
  const { agent: initialAgentId, published, error } = await searchParams;
  const [meRes, agentsRes] = await Promise.all([tryLoad(() => getMe()), tryLoad(() => listAgents())]);
  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const vp = me?.plan.voice_profile;
  const selectedAgent = agents.find((a) => a.agent_id === initialAgentId) ?? agents[0];

  return (
    <>
      <PageHeader
        title="Step 3: Listen, Confirm Script & Publish"
        subtitle="Hear your plan's Sarvam voice reading any script before launching outbound customer calls."
      >
        <Link className="btn btn-primary" href="/portal/campaigns">
          Next: Step 4 — Bulk Campaigns →
        </Link>
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {published ? (
        <p className="notice">
          Agent published and active! Proceed to Step 4 to upload phone lists or run a test call.
        </p>
      ) : null}
      {meRes.error ? <ErrorNotice error={meRes.error} /> : null}
      {agentsRes.error ? <ErrorNotice error={agentsRes.error} /> : null}

      {me ? (
        <section className="card">
          <strong style={{ fontSize: 14 }}>
            Your Plan Voice Profile ({me.plan.display_name})
          </strong>
          <p className="muted" style={{ margin: "6px 0 0", fontSize: 13 }}>
            Engine: <span className="mono">{vp?.tts_engine ?? "sarvam"}</span> • Model:{" "}
            <span className="mono">{vp?.llm_model ?? "gemini-3.5-flash"}</span> • Speed:{" "}
            <span className="mono">{(vp?.pace ?? 1.0).toFixed(2)}x</span> • Tone:{" "}
            <span className="mono">{vp?.emotion ?? "WARM_FRIENDLY"}</span>
          </p>
        </section>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Live Voice &amp; Script Tester</h2>
        <VoicePreviewClient
          brandName={me?.spoken_brand_name ?? "our business"}
          agents={agents}
          initialAgentId={initialAgentId}
        />
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Confirm &amp; Publish AI Agent</h2>
        {agents.length === 0 ? (
          <p className="muted" style={{ margin: 0, fontSize: 14 }}>
            You haven&apos;t created an agent yet.{" "}
            <Link href="/portal/agents" style={{ fontWeight: 600 }}>
              Go to Step 2 — AI Agent Team
            </Link>{" "}
            to add an Outbound Sales or Receptionist agent first.
          </p>
        ) : (
          <div style={{ display: "grid", gap: 12 }}>
            {selectedAgent ? (
              <div className="row" style={{ gap: 10, alignItems: "center" }}>
                <span>
                  Selected: <strong>{selectedAgent.name}</strong> ({selectedAgent.role})
                </span>
                <StatusPill status={selectedAgent.is_active ? "ACTIVE" : "PAUSED"} />
              </div>
            ) : null}
            <form action={publishAgentAction} className="row" style={{ gap: 10 }}>
              <select name="agent_id" defaultValue={selectedAgent?.agent_id ?? ""} required>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name} ({a.persona_name} • {a.is_active ? "ACTIVE" : "PAUSED"})
                  </option>
                ))}
              </select>
              <button className="btn btn-primary" type="submit">
                Confirm &amp; Publish Agent Live
              </button>
              <Link className="btn" href="/portal/campaigns">
                Next: Step 4 — Upload Numbers &amp; Call →
              </Link>
            </form>
          </div>
        )}
      </section>
    </>
  );
}
