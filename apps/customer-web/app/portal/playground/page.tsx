import Link from "next/link";

import { CustomerPlayground } from "@/components/customer-playground";
import { EmptyState, PageHeader, tryLoad } from "@/components/portal-ui";
import { getKnowledgeReadiness, getMe, listAgents } from "@/lib/customer-api";

export const dynamic = "force-dynamic";

export default async function CustomerPlaygroundPage({
  searchParams,
}: {
  searchParams: Promise<{ agent?: string }>;
}) {
  const { agent } = await searchParams;
  const [meRes, agentsRes, readinessRes] = await Promise.all([
    tryLoad(() => getMe()),
    tryLoad(() => listAgents()),
    tryLoad(() => getKnowledgeReadiness()),
  ]);
  const me = meRes.data;
  const agents = agentsRes.data ?? [];
  const readiness = readinessRes.data;
  const hasFacts = Boolean(me && me.active_fact_version !== null);
  const goldenReady = readiness ? readiness.ready : hasFacts;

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
            <Link className="btn btn-primary" href="/portal/knowledge">
              Complete Business Knowledge →
            </Link>
          </div>
        </div>
      ) : (
        <div style={{ display: "grid", gap: 16 }}>
          {!goldenReady && readiness ? (
            <section className="card" style={{ marginBottom: 0, borderColor: "var(--warn, #d97706)" }}>
              <strong>
                Complete Golden Data ({readiness.score_pct}%) Before Placing Your First Phone Call
              </strong>
              <p className="muted" style={{ margin: "6px 0 10px", fontSize: 13 }}>
                Your AI needs complete business prices, address, timings, and overview so it quotes
                real verified numbers instead of guessing:
              </p>
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                {readiness.checks
                  .filter((c) => !c.passed)
                  .map((c) => (
                    <Link
                      key={c.id}
                      href={`/portal/knowledge?tab=${c.tab}`}
                      className={c.required ? "btn btn-primary" : "btn"}
                      style={{ fontSize: 12 }}
                    >
                      {c.required ? "Required: " : "Optional: "}
                      {c.label} →
                    </Link>
                  ))}
              </div>
            </section>
          ) : null}

          <CustomerPlayground
            brandName={me?.spoken_brand_name ?? "Your Business"}
            hasFacts={hasFacts}
            agents={agents}
            initialAgentId={agent}
            ownerMobile={me?.owner_mobile_e164}
          />
        </div>
      )}
    </>
  );
}
