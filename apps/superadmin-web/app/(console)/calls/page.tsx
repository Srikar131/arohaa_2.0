import type { Metadata } from "next";
import Link from "next/link";

import { CallsTable } from "@/components/calls-table";
import { attempt, Empty, PageHead, Problem } from "@/components/ui";
import { getCalls, getCallsSummary, getTenants } from "@/lib/backend";
import { CALL_STATUS_OPTIONS, dateTime, duration } from "@/lib/format";

export const metadata: Metadata = { title: "Calls" };
export const dynamic = "force-dynamic";

interface Search {
  tenant?: string;
  status?: string;
  before?: string;
  view?: string;
}

function minutesLabel(totalSeconds: number): string {
  const mins = totalSeconds / 60;
  return `${mins.toFixed(1)} min (${duration(totalSeconds)})`;
}

export default async function CallsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const selectedTenant = search.tenant || undefined;
  const showAll = search.view === "all" || Boolean(search.status || search.before);
  const byBusinessView = !selectedTenant && !showAll;

  if (byBusinessView) {
    const summaryRes = await attempt(getCallsSummary);
    return (
      <>
        <PageHead
          title="Calls by business"
          lead="Inbound calls, outbound calls, and total spoken minutes per business. Click any business to open its calls, transcripts, and recordings."
        >
          <div className="segmented" role="group" aria-label="View">
            <Link href="/calls" aria-current="true">
              By business
            </Link>
            <Link href="/calls?view=all">All calls</Link>
          </div>
        </PageHead>

        {summaryRes.error ? <Problem error={summaryRes.error} /> : null}
        {summaryRes.data && summaryRes.data.length === 0 ? (
          <Empty title="No businesses registered yet">
            Businesses and their inbound/outbound call totals appear here as soon as an account signs up.
          </Empty>
        ) : null}
        {summaryRes.data && summaryRes.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Business</th>
                  <th>Plan</th>
                  <th className="num">Inbound</th>
                  <th className="num">Outbound</th>
                  <th className="num">Total calls</th>
                  <th className="num">Overall minutes</th>
                  <th>Last call (IST)</th>
                  <th>
                    <span className="sr-only">Open</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {summaryRes.data.map((b) => (
                  <tr key={b.tenant_id}>
                    <td>
                      <strong>{b.spoken_brand_name}</strong>
                      <div className="mono faint" style={{ fontSize: 12 }}>
                        {b.slug}
                      </div>
                    </td>
                    <td className="muted">{b.plan_name}</td>
                    <td className="num">{b.inbound_calls}</td>
                    <td className="num">{b.outbound_calls}</td>
                    <td className="num">
                      <strong>{b.total_calls}</strong>
                    </td>
                    <td className="num mono">{minutesLabel(b.total_seconds)}</td>
                    <td className="mono muted">{b.last_call_at ? dateTime(b.last_call_at) : "Never"}</td>
                    <td>
                      <Link className="btn btn-small btn-primary" href={`/calls?tenant=${encodeURIComponent(b.slug)}`}>
                        View calls ({b.total_calls})
                      </Link>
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

  const filters = {
    tenant: selectedTenant,
    status: CALL_STATUS_OPTIONS.some((option) => option.value === search.status) ? search.status : undefined,
    before: search.before || undefined,
  };
  const [page, tenants, summaryRes] = await Promise.all([
    attempt(() => getCalls(filters)),
    attempt(getTenants),
    selectedTenant ? attempt(getCallsSummary) : Promise.resolve({ data: undefined, error: undefined }),
  ]);
  const activeSummary = summaryRes.data?.find((b) => b.slug === selectedTenant);
  const filtered = Boolean(filters.tenant || filters.status);

  const older = new URLSearchParams();
  if (filters.tenant) older.set("tenant", filters.tenant);
  if (filters.status) older.set("status", filters.status);
  if (showAll && !filters.tenant) older.set("view", "all");
  if (page.data?.next_before) older.set("before", page.data.next_before);

  return (
    <>
      <PageHead
        title={activeSummary ? `Calls for ${activeSummary.spoken_brand_name}` : "All calls"}
        lead={
          activeSummary
            ? `Inbound: ${activeSummary.inbound_calls} • Outbound: ${activeSummary.outbound_calls} • Total: ${activeSummary.total_calls} • Overall: ${minutesLabel(activeSummary.total_seconds)}. Open any call for recording, transcript, and timings.`
            : "Every call, newest first. Open one for its recording, transcript and timings."
        }
      >
        <div className="segmented" role="group" aria-label="View">
          <Link href="/calls">By business</Link>
          <Link href="/calls?view=all" aria-current={!selectedTenant ? "true" : undefined}>
            All calls
          </Link>
        </div>
      </PageHead>

      <form className="filters" method="get">
        <input type="hidden" name="view" value="all" />
        <div className="field">
          <label htmlFor="tenant">Tenant</label>
          <select id="tenant" name="tenant" className="select" defaultValue={filters.tenant ?? ""}>
            <option value="">All tenants</option>
            {(tenants.data ?? []).map((tenant) => (
              <option key={tenant.slug} value={tenant.slug}>
                {tenant.spoken_brand_name}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="status">Outcome</label>
          <select id="status" name="status" className="select" defaultValue={filters.status ?? ""}>
            <option value="">Any outcome</option>
            {CALL_STATUS_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </div>
        <button className="btn" type="submit">
          Apply
        </button>
        {filtered || filters.before ? (
          <Link className="btn btn-quiet" href="/calls">
            ← All businesses
          </Link>
        ) : null}
      </form>

      {page.error ? <Problem error={page.error} /> : null}
      {page.data && page.data.calls.length === 0 ? (
        filtered || filters.before ? (
          <Empty title="No calls match">Change the filters, or go back to view all businesses.</Empty>
        ) : (
          <Empty title="No calls yet" action={{ href: "/live", label: "Make a test call" }}>
            Calls appear here as soon as one starts, from the phone number or from a browser test.
          </Empty>
        )
      ) : null}
      {page.data && page.data.calls.length > 0 ? <CallsTable calls={page.data.calls} /> : null}
      {page.data?.next_before ? (
        <p style={{ marginTop: 14 }}>
          <Link className="btn" href={`/calls?${older}`}>
            Older calls
          </Link>
        </p>
      ) : null}
    </>
  );
}
