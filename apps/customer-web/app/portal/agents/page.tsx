import { CheckCircle, Play, Plus, UserPlus, UsersThree } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { Avatar, EmptyState, ErrorNotice, PageHeader, tryLoad } from "@/components/portal-ui";
import { getTelephonyOverview, listAgents, listCalls, updateAgent } from "@/lib/customer-api";
import { formatPhone, formatRelativeIST, humanizeStatus, languageName } from "@/lib/format";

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
      return "Instant lead caller";
    case "INBOUND_RECEPTIONIST":
      return "24/7 receptionist";
    case "OUTBOUND_SALES":
      return "Campaign caller";
    case "FOLLOW_UP":
      return "Follow-up specialist";
    case "APPOINTMENT_REMINDER":
      return "Appointment reminders";
    case "FEEDBACK_RECOVERY":
      return "Feedback and recovery";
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
  const [loaded, telephonyRes, callsRes] = await Promise.all([
    tryLoad(() => listAgents()),
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listCalls(undefined, 50)),
  ]);
  const allAgents = loaded.data ?? [];
  const activeCount = allAgents.filter((a) => a.is_active).length;
  const pausedCount = allAgents.length - activeCount;
  const numbers = telephonyRes.data?.assigned_numbers ?? [];
  const forwardingAgent = telephonyRes.data?.forwarding?.forwarding_agent_id;
  const lastCallAt = new Map<string, string>();
  for (const call of callsRes.data ?? []) {
    if (call.agent_id && !lastCallAt.has(call.agent_id)) lastCallAt.set(call.agent_id, call.started_at);
  }

  const filtered =
    filter === "live"
      ? allAgents.filter((a) => a.is_active)
      : filter === "paused"
        ? allAgents.filter((a) => !a.is_active)
        : allAgents;

  const routingFor = (agentId: string, role: string) => {
    const [firstNumber, ...otherNumbers] = numbers.filter((n) => n.assigned_agent_id === agentId);
    if (firstNumber) return formatPhone(firstNumber.e164_number) + (otherNumbers.length ? ` +${otherNumbers.length}` : "");
    if (forwardingAgent === agentId) return "Your forwarded mobile";
    if (role === "SPEED_TO_LEAD") return "Lead forms and API";
    return "No number yet";
  };

  return (
    <>
      <PageHeader
        title="AI employees"
        subtitle="One employee per job. Open an employee to change what it says, what it knows, how it sounds, or to test it."
      >
        <Link className="btn btn-primary" href="/portal/onboarding">
          <UserPlus size={16} aria-hidden />
          Hire an employee
        </Link>
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          <span>{error}</span>
        </p>
      ) : null}
      {saved === "deleted" ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>Employee removed. Their past calls are still in Conversations.</span>
        </p>
      ) : null}

      {allAgents.length > 0 ? (
        <div className="spread" style={{ marginBottom: 16 }}>
          <div className="segmented" role="group" aria-label="Filter employees">
            <Link href="/portal/agents" aria-current={filter === "all" ? "true" : undefined}>
              All <span className="nav-count">{allAgents.length}</span>
            </Link>
            <Link href="/portal/agents?filter=live" aria-current={filter === "live" ? "true" : undefined}>
              Live <span className="nav-count">{activeCount}</span>
            </Link>
            <Link href="/portal/agents?filter=paused" aria-current={filter === "paused" ? "true" : undefined}>
              Paused <span className="nav-count">{pausedCount}</span>
            </Link>
          </div>
          <Link className="btn btn-ghost btn-sm" href="/portal/playground">
            <Play size={14} weight="fill" aria-hidden /> Practice room
          </Link>
        </div>
      ) : null}

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {allAgents.length === 0 && !loaded.error ? (
        <EmptyState
          icon={<UsersThree size={20} />}
          title="No AI employees yet"
          detail="Hire a receptionist, an instant lead caller or a campaign caller. It takes one screen, and you can hear it speak straight away."
          action={
            <Link className="btn btn-primary" href="/portal/onboarding">
              <UserPlus size={16} aria-hidden /> Hire your first employee
            </Link>
          }
        />
      ) : filtered.length === 0 ? (
        <EmptyState
          title={filter === "live" ? "No one is live right now" : "No paused employees"}
          detail={filter === "live" ? "Open an employee and choose Go live." : "Everyone you hired is working."}
        />
      ) : (
        <div className="employee-grid">
          {filtered.map((agent) => {
            const last = lastCallAt.get(agent.agent_id);
            return (
              <article key={agent.agent_id} className="employee-card">
                <Link className="employee-card-head" href={`/portal/agents/${agent.agent_id}`}>
                  <Avatar name={agent.persona_name} paused={!agent.is_active} />
                  <span style={{ minWidth: 0, flex: 1 }}>
                    <span className="cluster" style={{ gap: 8 }}>
                      <strong style={{ fontSize: 15 }}>{agent.persona_name}</strong>
                      {agent.is_active ? (
                        <span className="live">Live</span>
                      ) : (
                        <span className="live" data-off="true">
                          Paused
                        </span>
                      )}
                    </span>
                    <span className="muted truncate" style={{ display: "block", fontSize: 13 }}>
                      {jobLabel(agent.role)} · {agent.name}
                    </span>
                  </span>
                </Link>

                <dl className="employee-card-facts" style={{ margin: 0 }}>
                  <div>
                    <dt>Speaks</dt>
                    <dd>
                      {languageName(agent.primary_language)}
                      {(agent.supported_languages ?? []).length > 1 ? " +" : ""}
                    </dd>
                  </div>
                  <div>
                    <dt>Reached on</dt>
                    <dd title={routingFor(agent.agent_id, agent.role)}>{routingFor(agent.agent_id, agent.role)}</dd>
                  </div>
                  <div>
                    <dt>Last call</dt>
                    <dd>{last ? formatRelativeIST(last) : "None yet"}</dd>
                  </div>
                </dl>

                <p
                  className="muted"
                  style={{
                    fontSize: 13,
                    display: "-webkit-box",
                    WebkitLineClamp: 2,
                    WebkitBoxOrient: "vertical",
                    overflow: "hidden",
                  }}
                >
                  {agent.system_instructions || "Answers strictly from your verified business knowledge."}
                </p>

                <div className="cluster" style={{ marginTop: "auto" }}>
                  <Link className="btn btn-sm" href={`/portal/agents/${agent.agent_id}`}>
                    Open
                  </Link>
                  <Link className="btn btn-sm" href={`/portal/agents/${agent.agent_id}?tab=test`}>
                    <Play size={13} weight="fill" aria-hidden /> Test
                  </Link>
                  <form action={toggleAgentAction} style={{ marginLeft: "auto" }}>
                    <input type="hidden" name="agent_id" value={agent.agent_id} />
                    <input type="hidden" name="next_active" value={agent.is_active ? "false" : "true"} />
                    <button className="btn btn-ghost btn-sm" type="submit">
                      {agent.is_active ? "Pause" : "Go live"}
                    </button>
                  </form>
                </div>
              </article>
            );
          })}
          <Link
            className="employee-card"
            href="/portal/onboarding"
            style={{
              borderStyle: "dashed",
              boxShadow: "none",
              background: "transparent",
              placeItems: "center",
              alignContent: "center",
              textAlign: "center",
              minHeight: 200,
            }}
          >
            <span className="empty-icon" aria-hidden>
              <Plus size={18} />
            </span>
            <span>
              <strong style={{ display: "block" }}>Hire another employee</strong>
              <span className="muted" style={{ fontSize: 13 }}>
                Add a receptionist, lead caller or campaign caller.
              </span>
            </span>
          </Link>
        </div>
      )}
    </>
  );
}
