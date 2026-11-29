import { CheckCircle, XCircle } from "@phosphor-icons/react/dist/ssr";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { redirect } from "next/navigation";

import { CallsTable } from "@/components/calls-table";
import { attempt, Badge, Empty, Metric, PageHead, Problem } from "@/components/ui";
import {
  checkServices,
  creditTenantWallet,
  getCalls,
  getOverview,
  getTenants,
  updateTenantCompliance,
} from "@/lib/backend";
import { duration, rupees, WAIT_TARGET_MS, waitTone } from "@/lib/format";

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

async function quickVerifyAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  if (!tenantId) {
    redirect("/?error=Missing%20business%20ID.");
  }
  let ok = false;
  let errMsg = "Could not verify KYC.";
  try {
    await updateTenantCompliance(tenantId, {
      kyc_status: "VERIFIED",
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/");
  revalidatePath("/tenants");
  redirect("/?saved=verified");
}

async function quickCreditAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const operationId = String(form.get("operation_id") ?? "").trim() || undefined;
  if (!tenantId) {
    redirect("/?error=Missing%20business%20ID.");
  }
  let ok = false;
  let errMsg = "Could not credit business wallet.";
  try {
    await creditTenantWallet(tenantId, 50000, operationId);
    ok = true;
  } catch (err) {
    const raw = err instanceof Error ? err.message : errMsg;
    errMsg = /timeout|abort/i.test(raw)
      ? "Wallet credit timed out; check the tenant ledger before retrying."
      : raw;
  }
  if (!ok) {
    redirect(`/?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/");
  revalidatePath("/tenants");
  redirect("/?saved=credited");
}

export default async function CommandDeckPage({
  searchParams,
}: {
  searchParams: Promise<{ hours?: string; saved?: string; error?: string }>;
}) {
  const { hours: rawHours, saved, error } = await searchParams;
  const asked = Number(rawHours);
  const hours = RANGES.some((range) => range.hours === asked) ? asked : 24;

  const [overview, recent, services, tenantsRes] = await Promise.all([
    attempt(() => getOverview(hours)),
    attempt(() => getCalls({ limit: 8 })),
    checkServices(),
    attempt(() => getTenants()),
  ]);

  const stats = overview.data;
  const allTenants = tenantsRes.data ?? [];
  const pendingKyc = allTenants.filter((t) => t.kyc_status === "PENDING");
  const lowBalance = allTenants.filter(
    (t) => (t.billing_mode ?? "PREPAID_WALLET") === "PREPAID_WALLET" && (t.wallet_balance_paise ?? 0) < 600,
  );

  return (
    <>
      <PageHead
        title="Command Deck"
        lead="Live platform health, pending compliance approvals, and real-time voice telemetry on the Mumbai cluster."
      >
        <div className="row" style={{ gap: 8 }}>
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
          <Link className="btn btn-primary" href="/tenants">
            Tenants 360° ({allTenants.length})
          </Link>
        </div>
      </PageHead>

      {error ? (
        <p className="notice" data-tone="bad" role="alert" style={{ marginBottom: 14 }}>
          <span>{error}</span>
        </p>
      ) : null}

      {saved ? (
        <p className="notice" data-tone="info" style={{ marginBottom: 14 }}>
          <span>
            {saved === "verified"
              ? "Business KYC verified. Confirm A2P declaration in Tenant 360° to enable outbound lead dialing."
              : "Credited ₹500.00 to business wallet."}
          </span>
        </p>
      ) : null}

      {tenantsRes.error ? <Problem error={tenantsRes.error} /> : null}

      {pendingKyc.length > 0 || lowBalance.length > 0 || (stats?.open_questions ?? 0) > 0 ? (
        <section className="panel" style={{ marginBottom: 20 }}>
          <div className="panel-head">
            <h2>Action Required Queue</h2>
            <div className="row" style={{ gap: 6 }}>
              {pendingKyc.length > 0 ? <Badge tone="warn">{pendingKyc.length} KYC pending</Badge> : null}
              {lowBalance.length > 0 ? <Badge tone="warn">{lowBalance.length} low balance</Badge> : null}
              {(stats?.open_questions ?? 0) > 0 ? (
                <Link href="/needs-you">
                  <Badge tone="bad">{stats?.open_questions} Needs You waiting</Badge>
                </Link>
              ) : null}
            </div>
          </div>
          <div className="table-wrap" style={{ border: 0, borderRadius: 0 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Business</th>
                  <th>Status / Alert</th>
                  <th>Wallet</th>
                  <th>Facts &amp; Calls</th>
                  <th className="num">1-Click Command</th>
                </tr>
              </thead>
              <tbody>
                {pendingKyc.slice(0, 6).map((t) => (
                  <tr key={t.tenant_id}>
                    <td>
                      <Link href={`/tenants/${t.tenant_id}`} style={{ fontWeight: 600, color: "var(--accent)" }}>
                        {t.spoken_brand_name}
                      </Link>
                      <div className="mono faint" style={{ fontSize: 12 }}>
                        {t.slug}
                      </div>
                    </td>
                    <td>
                      <Badge tone="warn">KYC Pending</Badge>
                    </td>
                    <td className="mono">{rupees(t.wallet_balance_paise ?? 0)}</td>
                    <td className="mono">
                      {t.active_fact_version ? `v${t.active_fact_version}` : "no facts"} · {t.calls} calls
                    </td>
                    <td>
                      <div className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                        <form action={quickVerifyAction}>
                          <input type="hidden" name="tenant_id" value={t.tenant_id} />
                          <button className="btn btn-small btn-primary" type="submit">
                            Verify KYC
                          </button>
                        </form>
                        <form action={quickCreditAction}>
                          <input type="hidden" name="tenant_id" value={t.tenant_id} />
                          <input type="hidden" name="operation_id" value={crypto.randomUUID()} />
                          <button className="btn btn-small" type="submit">
                            + ₹500
                          </button>
                        </form>
                        <Link className="btn btn-small" href={`/tenants/${t.tenant_id}`}>
                          360° →
                        </Link>
                      </div>
                    </td>
                  </tr>
                ))}
                {lowBalance
                  .filter((t) => t.kyc_status !== "PENDING")
                  .slice(0, 4)
                  .map((t) => (
                    <tr key={`low-${t.tenant_id}`}>
                      <td>
                        <Link href={`/tenants/${t.tenant_id}`} style={{ fontWeight: 600, color: "var(--accent)" }}>
                          {t.spoken_brand_name}
                        </Link>
                      </td>
                      <td>
                        <Badge tone="bad">Low Balance</Badge>
                      </td>
                      <td className="mono">{rupees(t.wallet_balance_paise ?? 0)}</td>
                      <td className="mono">{t.calls} calls</td>
                      <td>
                        <div className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                          <form action={quickCreditAction}>
                            <input type="hidden" name="tenant_id" value={t.tenant_id} />
                            <input type="hidden" name="operation_id" value={crypto.randomUUID()} />
                            <button className="btn btn-small" type="submit">
                              + ₹500
                            </button>
                          </form>
                          <Link className="btn btn-small" href={`/tenants/${t.tenant_id}`}>
                            360° →
                          </Link>
                        </div>
                      </td>
                    </tr>
                  ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      {overview.error ? <Problem error={overview.error} /> : null}
      {stats ? (
        <dl className="metrics">
          <Metric label="Businesses" value={String(stats.total_tenants ?? allTenants.length)} note={`${pendingKyc.length} pending KYC`} />
          <Metric label="Calls" value={String(stats.calls)} note={`${stats.in_progress} in progress`} />
          <Metric label="Talk time" value={(stats.seconds / 60).toFixed(1)} unit="min" note={`${stats.turns} turns`} />
          <Metric
            label="Caller wait, P50"
            {...split(stats.wait_p50_ms)}
            tone={waitTone(stats.wait_p50_ms)}
            note={`Target ${duration(WAIT_TARGET_MS)}`}
          />
          <Metric label="Caller wait, P95" {...split(stats.wait_p95_ms)} note="Last sound to first audio" />
          <Metric
            label="Safe-script turns"
            value={String(stats.safe_script_turns)}
            tone={stats.safe_script_turns > 0 ? "warn" : undefined}
            note={`${stats.model_failed_turns} model errors`}
          />
          <Metric
            label="Open Needs-You"
            value={String(stats.open_questions)}
            tone={stats.open_questions > 0 ? "warn" : undefined}
            note="Waiting for reply"
          />
          <Metric label="DID Pool Free" value={String(stats.unassigned_dids ?? 0)} note="Ready in Carrier Fleet" />
        </dl>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>Cluster Services</h2>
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
          <h2>Latest Calls</h2>
          <Link href="/calls">All calls</Link>
        </div>
        {recent.error ? <Problem error={recent.error} /> : null}
        {recent.data && recent.data.calls.length === 0 ? (
          <Empty title="No calls yet" action={{ href: "/playground", label: "Open Voice & Agent Lab" }}>
            Calls appear here as soon as one starts from a business workspace or test phone.
          </Empty>
        ) : null}
        {recent.data && recent.data.calls.length > 0 ? <CallsTable calls={recent.data.calls} /> : null}
      </section>
    </>
  );
}
