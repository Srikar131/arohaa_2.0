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
        title="Rehearse & Test Call"
        subtitle="Call your own phone, talk live in your browser, or test replies with audio before connecting a public number."
      >
        <Link className="btn btn-primary" href="/portal/numbers?tab=buy">
          Attach Number &amp; Verify →
        </Link>
      </PageHeader>

      {!hasFacts ? (
        <div style={{ display: "grid", gap: 12 }}>
          <EmptyState
            title="Set up your first AI employee first"
            detail="Create an AI employee or save your business knowledge before testing."
          />
          <div>
            <Link className="btn btn-primary" href="/portal/onboarding">
              Hire AI Employee →
            </Link>
          </div>
        </div>
      ) : (
        <CustomerPlayground
          brandName={me?.spoken_brand_name ?? "Your Business"}
          hasFacts={hasFacts}
          agents={agents}
          initialAgentId={agent}
          ownerMobile={me?.owner_mobile_e164}
        />
      )}
    </>
  );
}
