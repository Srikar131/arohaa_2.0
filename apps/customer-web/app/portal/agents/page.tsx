import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { listAgents, updateAgent } from "@/lib/customer-api";
import { humanizeStatus } from "@/lib/format";

export const dynamic = "force-dynamic";

async function toggleAgentAction(form: FormData) {
  "use server";
  const id = String(form.get("agent_id") ?? "").trim();
  const nextActive = form.get("next_active") === "true";
  if (!id) {
    redirect("/portal/agents?error=Missing%20employee%20ID.");
  }
  let ok = false;
  let errMsg = "Could not update AI employee.";
  try {
    await updateAgent(id, { is_active: nextActive });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/agents?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/agents");
  revalidatePath("/portal");
  redirect("/portal/agents");
}

function jobLabel(role: string): string {
  switch (role) {
    case "SPEED_TO_LEAD":
      return "Instant Leads";
    case "INBOUND_RECEPTIONIST":
      return "Inbound Reception";
    case "OUTBOUND_SALES":
      return "Bulk Campaigns";
    default:
      return humanizeStatus(role);
  }
}

export default async function CustomerAgentsPage({
  searchParams,
}: {
  searchParams: Promise<{ filter?: string; saved?: string; error?: string }>;
}) {
  const { filter = "all", saved, error } = await searchParams;
  const loaded = await tryLoad(() => listAgents());
  const allAgents = loaded.data ?? [];
  const activeCount = allAgents.filter((a) => a.is_active).length;
  const pausedCount = allAgents.length - activeCount;

  const filtered =
    filter === "live"
      ? allAgents.filter((a) => a.is_active)
      : filter === "paused"
        ? allAgents.filter((a) => !a.is_active)
        : allAgents;

  return (
    <>
      <PageHeader
        title="AI Employees"
        subtitle="One employee per job. Open any employee to refine its script, verified knowledge, voice, or place a test call."
      >
        <Link className="btn btn-primary" href="/portal/onboarding">
          + Hire Employee
        </Link>
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved === "deleted" ? (
        <p className="notice" data-tone="ok">
          AI employee removed.
        </p>
      ) : null}

      <div className="row" style={{ justifyContent: "space-between", marginBottom: 16 }}>
        <div className="segmented" role="group" aria-label="Filter employees">
          <Link href="/portal/agents" aria-current={filter === "all" ? "true" : undefined}>
            All ({allAgents.length})
          </Link>
          <Link href="/portal/agents?filter=live" aria-current={filter === "live" ? "true" : undefined}>
            Live ({activeCount})
          </Link>
          <Link href="/portal/agents?filter=paused" aria-current={filter === "paused" ? "true" : undefined}>
            Paused ({pausedCount})
          </Link>
        </div>
      </div>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {filtered.length === 0 ? (
        <EmptyState
          title="No AI employees here yet"
          detail="Hire your first AI employee in one quick screen and test it immediately."
        />
      ) : (
        <div className="employee-grid">
          {filtered.map((agent) => (
            <section key={agent.agent_id} className="card" style={{ marginBottom: 0, display: "grid", gap: 12 }}>
              <div className="row" style={{ justifyContent: "space-between", alignItems: "flex-start" }}>
                <div>
                  <strong style={{ fontSize: 16 }}>{agent.persona_name}</strong>
                  <div className="muted" style={{ fontSize: 13 }}>
                    {agent.name}
                  </div>
                </div>
                <StatusPill status={agent.is_active ? "ACTIVE" : "PAUSED"} />
              </div>

              <div className="row" style={{ gap: 6 }}>
                <span className="badge">{jobLabel(agent.role)}</span>
                <span className="badge">{agent.primary_language}</span>
                <span className="badge">
                  {agent.voice_config?.voices?.[agent.primary_language] ?? "Default voice"}
                </span>
              </div>

              <p className="muted" style={{ margin: 0, fontSize: 13 }}>
                {agent.system_instructions
                  ? `${agent.system_instructions.slice(0, 120)}${agent.system_instructions.length > 120 ? "…" : ""}`
                  : "Answers strictly from your verified business knowledge."}
              </p>

              <div className="row" style={{ gap: 8, marginTop: "auto" }}>
                <Link className="btn btn-primary" href={`/portal/agents/${agent.agent_id}`}>
                  Open Workspace
                </Link>
                <Link className="btn" href={`/portal/agents/${agent.agent_id}?tab=test`}>
                  Test Call
                </Link>
                <form action={toggleAgentAction}>
                  <input type="hidden" name="agent_id" value={agent.agent_id} />
                  <input type="hidden" name="next_active" value={agent.is_active ? "false" : "true"} />
                  <button className="btn" type="submit">
                    {agent.is_active ? "Pause" : "Activate"}
                  </button>
                </form>
              </div>
            </section>
          ))}
        </div>
      )}
    </>
  );
}
