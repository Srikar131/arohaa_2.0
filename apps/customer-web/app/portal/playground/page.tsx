import Link from "next/link";

import { CustomerPlayground } from "@/components/customer-playground";
import { EmptyState, PageHeader, tryLoad } from "@/components/portal-ui";
import { getMe, listAgents } from "@/lib/customer-api";

export const dynamic = "force-dynamic";

export default async function CustomerPlaygroundPage({
  searchParams,
}: {
  searchParams: Promise<{ agent?: string }>;
}) {
  const { agent } = await searchParams;
  const [meRes, agentsRes] = await Promise.all([tryLoad(() => getMe()), tryLoad(() => listAgents())]);
  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const hasFacts = Boolean(me && me.active_fact_version !== null);

  return (
    <>
      <PageHeader
        title="Step 3: Agent Playground"
        subtitle="Talk live from your browser or test text + Sarvam audio with any agent before connecting phone numbers."
      >
        <Link className="btn btn-primary" href="/portal/numbers">
          Next: Step 4 — Phone Numbers &amp; Routing →
        </Link>
      </PageHeader>

      {!hasFacts ? (
        <div style={{ display: "grid", gap: 12 }}>
          <EmptyState
            title="Complete Step 1 (Business & Facts) first"
            detail="Save and activate your services, pricing, and policies before testing in the Playground."
          />
          <div>
            <Link className="btn btn-primary" href="/portal/knowledge">
              Go to Step 1: Business &amp; Facts →
            </Link>
          </div>
        </div>
      ) : (
        <CustomerPlayground
          brandName={me?.spoken_brand_name ?? "Your Business"}
          hasFacts={hasFacts}
          agents={agents}
          initialAgentId={agent}
        />
      )}
    </>
  );
}
