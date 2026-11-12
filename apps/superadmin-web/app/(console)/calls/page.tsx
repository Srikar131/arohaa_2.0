import type { Metadata } from "next";
import Link from "next/link";

import { CallsTable } from "@/components/calls-table";
import { attempt, Empty, PageHead, Problem } from "@/components/ui";
import { getCalls, getTenants } from "@/lib/backend";
import { CALL_STATUS_OPTIONS } from "@/lib/format";

export const metadata: Metadata = { title: "Calls" };
export const dynamic = "force-dynamic";

interface Search {
  tenant?: string;
  status?: string;
  before?: string;
}

export default async function CallsPage({ searchParams }: { searchParams: Promise<Search> }) {
  const search = await searchParams;
  const filters = {
    tenant: search.tenant || undefined,
    status: CALL_STATUS_OPTIONS.some((option) => option.value === search.status) ? search.status : undefined,
    before: search.before || undefined,
  };
  const [page, tenants] = await Promise.all([attempt(() => getCalls(filters)), attempt(getTenants)]);
  const filtered = Boolean(filters.tenant || filters.status);

  const older = new URLSearchParams();
  if (filters.tenant) older.set("tenant", filters.tenant);
  if (filters.status) older.set("status", filters.status);
  if (page.data?.next_before) older.set("before", page.data.next_before);

  return (
    <>
      <PageHead title="Calls" lead="Every call, newest first. Open one for its recording, transcript and timings." />

      <form className="filters" method="get">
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
            Clear
          </Link>
        ) : null}
      </form>

      {page.error ? <Problem error={page.error} /> : null}
      {page.data && page.data.calls.length === 0 ? (
        filtered || filters.before ? (
          <Empty title="No calls match">Change the filters, or clear them to see every call.</Empty>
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
