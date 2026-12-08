import { ChatCircleDots, FunnelSimple, Play, X } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { CallRow } from "@/components/call-row";
import { EmptyState, ErrorNotice, PageHeader, Stat, tryLoad } from "@/components/portal-ui";
import { listAgents, listCalls } from "@/lib/customer-api";
import { formatDayIST, formatDuration, formatRupeesShort } from "@/lib/format";

export const dynamic = "force-dynamic";

// How many calls the page loads. The gateway allows up to 200; the summary says when the list is cut.
const PAGE_SIZE = 100;

const STATUS_FILTERS = [
  { key: "", label: "All" },
  { key: "COMPLETED_RESOLVED", label: "Resolved" },
  { key: "ESCALATED_NEEDS_YOU", label: "Needs you" },
  { key: "MISSED_1601_WA_SENT", label: "Missed" },
] as const;

const DIRECTION_FILTERS = [
  { key: "", label: "Any direction" },
  { key: "INBOUND", label: "Incoming" },
  { key: "OUTBOUND", label: "Outgoing" },
  { key: "WEBRTC_SIM", label: "Browser tests" },
] as const;

type Filters = { status: string; direction: string; agent: string };

function hrefWith(current: Filters, change: Partial<Filters>): string {
  const next = { ...current, ...change };
  const query = new URLSearchParams();
  if (next.status) query.set("status", next.status);
  if (next.direction) query.set("direction", next.direction);
  if (next.agent) query.set("agent", next.agent);
  const qs = query.toString();
  return qs ? `/portal/calls?${qs}` : "/portal/calls";
}

export default async function CustomerCallsPage({
  searchParams,
}: {
  searchParams: Promise<{ status?: string; direction?: string; agent?: string }>;
}) {
  const sp = await searchParams;
  const filters: Filters = { status: sp.status ?? "", direction: sp.direction ?? "", agent: sp.agent ?? "" };
  const [loaded, agentsRes] = await Promise.all([
    tryLoad(() => listCalls(filters.status || undefined, PAGE_SIZE)),
    tryLoad(() => listAgents()),
  ]);
  const agents = agentsRes.data ?? [];
  const nameOf = new Map(agents.map((a) => [a.agent_id, a.persona_name]));
  const loadedCalls = loaded.data ?? [];
  const calls = loadedCalls.filter(
    (c) => (!filters.direction || c.direction === filters.direction) && (!filters.agent || c.agent_id === filters.agent),
  );
  const filtered = Boolean(filters.status || filters.direction || filters.agent);

  const talkSeconds = calls.reduce((sum, c) => sum + (c.duration_seconds || 0), 0);
  const billedPaise = calls.reduce((sum, c) => sum + (c.charged_amount_paise || 0), 0);
  const resolved = calls.filter((c) => c.call_status === "COMPLETED_RESOLVED").length;
  const needsYou = calls.filter((c) => c.call_status === "ESCALATED_NEEDS_YOU").length;

  const days: Array<{ label: string; items: typeof calls }> = [];
  for (const call of calls) {
    const label = formatDayIST(call.started_at);
    const last = days[days.length - 1];
    if (last && last.label === label) last.items.push(call);
    else days.push({ label, items: [call] });
  }

  const firstAgent = agents[0];
  const testHref = firstAgent ? `/portal/agents/${firstAgent.agent_id}?tab=test` : "/portal/onboarding";

  return (
    <>
      <PageHeader
        title="Conversations"
        subtitle="Every call your AI employees took or made. Open one to hear the recording, read the transcript and see what was captured."
      />

      <div className="filter-bar">
        <div className="segmented" role="group" aria-label="Filter by result">
          {STATUS_FILTERS.map((f) => (
            <Link
              key={f.label}
              href={hrefWith(filters, { status: f.key })}
              aria-current={filters.status === f.key ? "true" : undefined}
            >
              {f.label}
            </Link>
          ))}
        </div>
        <div className="segmented" role="group" aria-label="Filter by direction">
          {DIRECTION_FILTERS.map((f) => (
            <Link
              key={f.label}
              href={hrefWith(filters, { direction: f.key })}
              aria-current={filters.direction === f.key ? "true" : undefined}
            >
              {f.label}
            </Link>
          ))}
        </div>
        {agents.length > 1 ? (
          <div className="segmented" role="group" aria-label="Filter by employee">
            <Link href={hrefWith(filters, { agent: "" })} aria-current={!filters.agent ? "true" : undefined}>
              Everyone
            </Link>
            {agents.map((a) => (
              <Link
                key={a.agent_id}
                href={hrefWith(filters, { agent: a.agent_id })}
                aria-current={filters.agent === a.agent_id ? "true" : undefined}
              >
                {a.persona_name}
              </Link>
            ))}
          </div>
        ) : filters.agent ? (
          <Link className="chip-link" href={hrefWith(filters, { agent: "" })}>
            {nameOf.get(filters.agent) ?? "One employee"} <X size={12} aria-label="Remove filter" />
          </Link>
        ) : null}
      </div>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {!loaded.error && calls.length > 0 ? (
        <div className="stat-strip" style={{ marginBottom: 16 }}>
          <Stat
            label="Conversations"
            value={String(calls.length)}
            meta={loadedCalls.length >= PAGE_SIZE ? `Latest ${PAGE_SIZE} loaded` : filtered ? "Matching your filters" : "All time"}
          />
          <Stat label="Talk time" value={formatDuration(talkSeconds)} meta="Across these calls" />
          <Stat label="Billed" value={formatRupeesShort(billedPaise)} meta="Billed every 30 seconds" />
          <Stat
            label="Resolved"
            value={`${resolved} of ${calls.length}`}
            meta={needsYou > 0 ? `${needsYou} sent to Needs you` : "None needed you"}
            tone={needsYou > 0 ? "warn" : undefined}
            href={needsYou > 0 ? "/portal/escalations" : undefined}
          />
        </div>
      ) : null}

      {!loaded.error && calls.length === 0 ? (
        filtered ? (
          <EmptyState
            icon={<FunnelSimple size={20} />}
            title="Nothing matches these filters"
            detail="Try another result or direction, or clear the filters to see every conversation."
            action={
              <Link className="btn btn-sm" href="/portal/calls">
                Clear filters
              </Link>
            }
          />
        ) : (
          <EmptyState
            icon={<ChatCircleDots size={20} />}
            title="No conversations yet"
            detail="When your employees take or make a call, it lands here with the recording, the transcript and the outcome. A browser test counts too."
            action={
              <Link className="btn btn-primary btn-sm" href={testHref}>
                <Play size={14} weight="fill" aria-hidden /> {firstAgent ? `Test ${firstAgent.persona_name}` : "Hire an employee"}
              </Link>
            }
          />
        )
      ) : null}

      {days.length > 0 ? (
        <section className="panel">
          <div className="list">
            {days.map((day) => (
              <div key={day.label} role="group" aria-label={day.label}>
                <div className="list-group-label">
                  <span>{day.label}</span>
                  <span className="tabular">
                    {day.items.length} {day.items.length === 1 ? "call" : "calls"}
                  </span>
                </div>
                {day.items.map((call) => (
                  <CallRow
                    key={call.call_id}
                    call={call}
                    employee={call.agent_id ? nameOf.get(call.agent_id) : null}
                    time="clock"
                  />
                ))}
              </div>
            ))}
          </div>
        </section>
      ) : null}
    </>
  );
}
