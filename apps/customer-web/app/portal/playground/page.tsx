import { ArrowRight, BookOpenText, ListChecks, Phone, UserPlus } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { CustomerPlayground } from "@/components/customer-playground";
import { EmptyState, ErrorNotice, PageHeader, tryLoad } from "@/components/portal-ui";
import { getKnowledgeReadiness, getMe, listAgents } from "@/lib/customer-api";
import { READINESS_LABELS } from "@/lib/format";

export const dynamic = "force-dynamic";

export default async function CustomerPlaygroundPage({ searchParams }: { searchParams: Promise<{ agent?: string }> }) {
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
  const missing = readiness ? readiness.checks.filter((c) => !c.passed) : [];
  const missingRequired = missing.filter((c) => c.required);

  return (
    <>
      <PageHeader
        title="Practice call"
        subtitle="Talk to an employee in your browser, or have it ring your own phone, before real callers reach it. Browser practice is free."
      >
        <Link className="btn" href="/portal/numbers">
          <Phone size={16} aria-hidden /> Phone numbers
        </Link>
      </PageHeader>

      {meRes.error ? <ErrorNotice error={meRes.error} /> : null}

      {me && !hasFacts ? (
        <EmptyState
          icon={<BookOpenText size={20} />}
          title="Save your business knowledge first"
          detail="Your employee needs your services, prices, hours and address before it can practise, so it never has to guess."
          action={
            <Link className="btn btn-primary btn-sm" href="/portal/knowledge">
              Open business knowledge <ArrowRight size={12} aria-hidden />
            </Link>
          }
        />
      ) : me && agentsRes.data && agents.length === 0 ? (
        <EmptyState
          icon={<UserPlus size={20} />}
          title="Hire an employee to practise with"
          detail="Pick a role, a language and a voice. It takes about two minutes."
          action={
            <Link className="btn btn-primary btn-sm" href="/portal/onboarding">
              Hire an employee <ArrowRight size={12} aria-hidden />
            </Link>
          }
        />
      ) : me ? (
        <div className="stack">
          {missingRequired.length > 0 ? (
            <section className="panel" aria-labelledby="practice-gaps">
              <div className="panel-body spread" style={{ flexWrap: "wrap", gap: 12 }}>
                <span className="stack-sm" style={{ gap: 2 }}>
                  <strong id="practice-gaps" style={{ fontSize: 14, display: "flex", alignItems: "center", gap: 8 }}>
                    <ListChecks size={16} aria-hidden /> Practise freely. Finish these before real calls.
                  </strong>
                  <span className="muted" style={{ fontSize: 13 }}>
                    Without them your employee sends those questions to Needs you instead of answering.
                  </span>
                </span>
                <span className="cluster" style={{ gap: 6 }}>
                  {missing.map((c) => (
                    <Link
                      key={c.id}
                      className="chip-link"
                      data-tone={c.required ? "warn" : undefined}
                      href={`/portal/knowledge?tab=${c.tab}`}
                    >
                      {READINESS_LABELS[c.id] ?? c.label}
                      {c.required ? null : <span className="chip-meta">optional</span>}
                    </Link>
                  ))}
                </span>
              </div>
            </section>
          ) : null}

          <CustomerPlayground
            brandName={me.spoken_brand_name ?? "Your business"}
            hasFacts={hasFacts}
            agents={agents}
            initialAgentId={agent}
            ownerMobile={me.owner_mobile_e164}
          />
        </div>
      ) : null}
    </>
  );
}
