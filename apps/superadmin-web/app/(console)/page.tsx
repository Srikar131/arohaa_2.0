import { CheckCircle, XCircle } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { CallsTable } from "@/components/calls-table";
import { attempt, Empty, Metric, PageHead, Problem } from "@/components/ui";
import { checkServices, getCalls, getOverview } from "@/lib/backend";
import { duration, WAIT_TARGET_MS, waitTone } from "@/lib/format";

// Every number on this page is read at the moment it is opened.
export const dynamic = "force-dynamic";

const RANGES = [
  { hours: 24, label: "24 hours" },
  { hours: 168, label: "7 days" },
  { hours: 720, label: "30 days" },
];

function split(ms: number | null): { value: string; unit?: string } {
  if (ms === null) return { value: "n/a" };
  const [value, unit] = duration(ms).split(" ");
  return { value: value ?? "n/a", unit };
}

export default async function OverviewPage({ searchParams }: { searchParams: Promise<{ hours?: string }> }) {
  const asked = Number((await searchParams).hours);
  const hours = RANGES.some((range) => range.hours === asked) ? asked : 24;
  const [overview, recent, services] = await Promise.all([
    attempt(() => getOverview(hours)),
    attempt(() => getCalls({ limit: 8 })),
    checkServices(),
  ]);
  const stats = overview.data;

  return (
    <>
      <PageHead title="Overview" lead="What callers experienced, measured turn by turn on the Mumbai server.">
        <div className="segmented" role="group" aria-label="Time range">
          {RANGES.map((range) => (
            <Link
              key={range.hours}
              href={range.hours === 24 ? "/" : `/?hours=${range.hours}`}
              aria-current={range.hours === hours ? "true" : undefined}
            >
              {range.label}
            </Link>
          ))}
        </div>
      </PageHead>

      {overview.error ? <Problem error={overview.error} /> : null}
      {stats ? (
        <dl className="metrics">
          <Metric label="Calls" value={String(stats.calls)} note={`${stats.in_progress} in progress`} />
          <Metric label="Talk time" value={(stats.seconds / 60).toFixed(1)} unit="min" note={`${stats.turns} turns`} />
          <Metric
            label="Caller wait, P50"
            {...split(stats.wait_p50_ms)}
            tone={waitTone(stats.wait_p50_ms)}
            note={`Target ${duration(WAIT_TARGET_MS)}`}
          />
          <Metric
            label="Caller wait, P95"
            {...split(stats.wait_p95_ms)}
            note="Last sound to first audio"
          />
          <Metric label="Model first text, P50" {...split(stats.llm_p50_ms)} note={`P95 ${duration(stats.llm_p95_ms)}`} />
          <Metric
            label="Safe-script turns"
            value={String(stats.safe_script_turns)}
            tone={stats.safe_script_turns > 0 ? "warn" : undefined}
            note={`${stats.model_failed_turns} from a model failure`}
          />
          <Metric
            label="Failed calls"
            value={String(stats.failed)}
            tone={stats.failed > 0 ? "bad" : undefined}
            note={`${stats.escalated} ended needing the owner`}
          />
          <Metric
            label="Questions waiting"
            value={String(stats.open_questions)}
            tone={stats.open_questions > 0 ? "warn" : undefined}
            note="Open under Needs you"
          />
        </dl>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>Services on this server</h2>
        </div>
        <div className="table-wrap">
          <table className="table">
            <tbody>
              {services.map((service) => (
                <tr key={service.name}>
                  <td style={{ width: 220 }}>{service.name}</td>
                  <td style={{ width: 130 }}>
                    <span className="badge" data-tone={service.ok ? "ok" : "bad"}>
                      {service.ok ? <CheckCircle size={13} weight="fill" /> : <XCircle size={13} weight="fill" />}
                      {service.ok ? "Up" : "Down"}
                    </span>
                  </td>
                  <td className="muted">{service.detail}</td>
                  <td className="num muted">{service.latencyMs} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Latest calls</h2>
          <Link href="/calls">All calls</Link>
        </div>
        {recent.error ? <Problem error={recent.error} /> : null}
        {recent.data && recent.data.calls.length === 0 ? (
          <Empty title="No calls yet" action={{ href: "/live", label: "Make a test call" }}>
            Calls appear here as soon as one starts, from the phone number or from a browser test.
          </Empty>
        ) : null}
        {recent.data && recent.data.calls.length > 0 ? <CallsTable calls={recent.data.calls} /> : null}
      </section>
    </>
  );
}
