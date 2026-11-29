import type { Metadata } from "next";
import { revalidatePath } from "next/cache";
import Link from "next/link";
import { notFound, redirect } from "next/navigation";

import { CallsTable } from "@/components/calls-table";
import { Badge, Empty, Metric, PageHead } from "@/components/ui";
import {
  assignTenantDid,
  assignTenantPlan,
  createTenantAgent,
  creditTenantWallet,
  getBillingPlans,
  getTenantDetail,
  launchTenantCampaign,
  releaseTenantDid,
  replyToEscalation,
  seedDidPool,
  sovereignUnlockTenant,
  updateTenantAgent,
  updateTenantCampaign,
  updateTenantCompliance,
} from "@/lib/backend";
import { dateTime, language, percent, rupees, rupeesFromSubpaise } from "@/lib/format";

export const metadata: Metadata = { title: "Tenant 360° Throne" };
export const dynamic = "force-dynamic";

async function creditAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const amountPaise = Math.round(Number(form.get("amount_inr")) * 100);
  if (tenantId && Number.isFinite(amountPaise) && amountPaise > 0) {
    await creditTenantWallet(tenantId, amountPaise).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Wallet%20credited`);
}

async function switchPlanAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const planSlug = String(form.get("plan_slug") ?? "").trim();
  if (tenantId && planSlug) {
    await assignTenantPlan(tenantId, planSlug).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Plan%20updated`);
}

async function complianceAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  if (tenantId) {
    await updateTenantCompliance(tenantId, {
      kyc_status: String(form.get("kyc_status") ?? "VERIFIED"),
      a2p_declaration_ref: String(form.get("a2p_declaration_ref") ?? "").trim() || null,
      dlt_entity_id: String(form.get("dlt_entity_id") ?? "").trim() || null,
      account_status: (String(form.get("account_status") ?? "ACTIVE") as "ACTIVE" | "OFFBOARDED"),
    }).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Compliance%20updated`);
}

async function assignDidAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const numberId = String(form.get("number_id") ?? "").trim();
  if (tenantId && numberId) {
    await assignTenantDid(tenantId, numberId).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Number%20assigned`);
}

async function releaseDidAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const numberId = String(form.get("number_id") ?? "").trim();
  if (tenantId && numberId) {
    await releaseTenantDid(tenantId, numberId).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Number%20released`);
}

async function seedPoolAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  await seedDidPool().catch(() => undefined);
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=DID%20pool%20seeded`);
}

async function updateAgentAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  const primaryLanguage = String(form.get("primary_language") ?? "te-IN");
  const languageMode = String(form.get("language_mode") ?? "AUTO") === "STRICT" ? "STRICT" : "AUTO";
  const emotion = String(form.get("emotion") ?? "WARM_FRIENDLY");
  const pace = Number(form.get("pace") ?? "1") || 1.0;
  const bargeIn = form.get("barge_in") === "true";
  const supported =
    languageMode === "STRICT"
      ? [primaryLanguage]
      : Array.from(new Set([primaryLanguage, "te-IN", "hi-IN", "en-IN"]));
  let liveTools: Array<Record<string, unknown>> = [];
  try {
    const rawTools = JSON.parse(String(form.get("live_tools_json") ?? "[]")) as unknown;
    if (Array.isArray(rawTools)) {
      liveTools = rawTools.filter((item): item is Record<string, unknown> => Boolean(item && typeof item === "object"));
    }
  } catch {
    liveTools = [];
  }
  const liveToolNames = liveTools.map((t) => String(t.name ?? "").trim()).filter(Boolean);
  if (tenantId && agentId) {
    await updateTenantAgent(tenantId, agentId, {
      name: String(form.get("name") ?? "").trim(),
      role: String(form.get("role") ?? "OUTBOUND_SALES"),
      persona_name: String(form.get("persona_name") ?? "").trim(),
      primary_language: primaryLanguage,
      supported_languages: supported,
      system_instructions: String(form.get("system_instructions") ?? "").trim(),
      voice_config: {
        language_mode: languageMode,
        asr_language: languageMode === "STRICT" ? primaryLanguage : "auto",
        emotion,
        pace,
        barge_in: bargeIn,
      },
      trigger_config: { live_tools: liveTools },
      tools_enabled: Array.from(
        new Set(["capture_lead_details", "book_appointment", "schedule_callback", ...liveToolNames]),
      ),
      is_active: form.get("is_active") === "true",
    }).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=AI%20employee%20updated`);
}

async function sovereignUnlockAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const creditInr = Math.max(0, Math.round(Number(form.get("credit_inr") ?? "500") || 0));
  if (tenantId) {
    await sovereignUnlockTenant(tenantId, creditInr * 100).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=All%20restrictions%20unlocked`);
}

async function createAgentAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const primaryLanguage = String(form.get("primary_language") ?? "te-IN");
  const languageMode = String(form.get("language_mode") ?? "AUTO") === "STRICT" ? "STRICT" : "AUTO";
  const supported =
    languageMode === "STRICT"
      ? [primaryLanguage]
      : Array.from(new Set([primaryLanguage, "te-IN", "hi-IN", "en-IN"]));
  if (tenantId) {
    await createTenantAgent(tenantId, {
      name: String(form.get("name") ?? "AI Voice Specialist").trim(),
      role: String(form.get("role") ?? "OUTBOUND_SALES"),
      persona_name: String(form.get("persona_name") ?? "Kavya").trim(),
      primary_language: primaryLanguage,
      supported_languages: supported,
      voice_config: {
        gender: String(form.get("gender") ?? "female"),
        language_mode: languageMode,
        asr_language: languageMode === "STRICT" ? primaryLanguage : "auto",
        emotion: String(form.get("emotion") ?? "WARM_FRIENDLY"),
        pace: Number(form.get("pace") ?? "1") || 1.0,
        barge_in: form.get("barge_in") !== "false",
      },
      system_instructions: String(form.get("system_instructions") ?? "").trim(),
      is_active: true,
    }).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=AI%20employee%20created`);
}

function parseCampaignLines(raw: string): Array<{ phone: string; name?: string; note?: string }> {
  const rows: Array<{ phone: string; name?: string; note?: string }> = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const parts = trimmed.split(/[\t,|]/).map((p) => p.trim());
    if (!parts[0]) continue;
    rows.push({
      phone: parts[0],
      name: parts[1] || undefined,
      note: parts.slice(2).join(" ") || undefined,
    });
  }
  return rows;
}

async function launchCampaignAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const leads = parseCampaignLines(String(form.get("leads_text") ?? ""));
  if (tenantId && leads.length > 0) {
    await launchTenantCampaign(tenantId, {
      name: String(form.get("name") ?? "Operator Bulk Test").trim(),
      agent_id: String(form.get("agent_id") ?? "").trim() || null,
      calling_window:
        String(form.get("calling_window") ?? "ANYTIME_24X7") === "TRAI_09_21_IST"
          ? "TRAI_09_21_IST"
          : "ANYTIME_24X7",
      leads,
      start_immediately: true,
    }).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Bulk%20campaign%20launched`);
}

async function toggleCampaignAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const campaignId = String(form.get("campaign_id") ?? "").trim();
  const status = String(form.get("status") ?? "RUNNING") as "DRAFT" | "RUNNING" | "PAUSED";
  const callingWindow = String(form.get("calling_window") ?? "").trim() as
    | "TRAI_09_21_IST"
    | "ANYTIME_24X7"
    | "";
  if (tenantId && campaignId) {
    await updateTenantCampaign(tenantId, campaignId, {
      status,
      ...(callingWindow ? { calling_window: callingWindow } : {}),
    }).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Campaign%20updated`);
}

async function replyEscAction(form: FormData) {
  "use server";
  const tenantId = String(form.get("tenant_id") ?? "").trim();
  const escId = String(form.get("escalation_id") ?? "").trim();
  const replyText = String(form.get("reply_text") ?? "").trim();
  if (escId && replyText) {
    await replyToEscalation(escId, {
      reply_text: replyText,
      save_to_fact_graph: true,
      schedule_callback: false,
    }).catch(() => undefined);
  }
  revalidatePath(`/tenants/${tenantId}`);
  redirect(`/tenants/${encodeURIComponent(tenantId)}?saved=Escalation%20resolved`);
}

export default async function TenantThronePage({
  params,
  searchParams,
}: {
  params: Promise<{ id: string }>;
  searchParams: Promise<{ saved?: string }>;
}) {
  const { id } = await params;
  const { saved } = await searchParams;

  const [detail, plans] = await Promise.all([
    getTenantDetail(id).catch(() => null),
    getBillingPlans().catch(() => []),
  ]);

  if (!detail) {
    notFound();
  }

  const t = detail.tenant;
  const fg = detail.active_fact_graph;
  const kycMeta = detail.kyc_submission?.metadata;

  return (
    <>
      <PageHead
        title={`${t.spoken_brand_name} — 360° Command`}
        lead={`${t.legal_business_name} · ${t.slug} · Owner: ${t.owner_name ?? "—"} (${t.owner_email ?? "no email"} · ${t.owner_mobile_e164 ?? "—"})`}
      >
        <div className="row" style={{ gap: 8 }}>
          <Badge tone={t.account_status === "ACTIVE" ? "ok" : "bad"}>{t.account_status}</Badge>
          <Badge tone={t.kyc_status === "VERIFIED" ? "ok" : t.kyc_status === "SUSPENDED" ? "bad" : "warn"}>
            KYC {t.kyc_status}
          </Badge>
          <Link className="btn" href="/live">
            Simulate Call
          </Link>
          <form action={sovereignUnlockAction}>
            <input type="hidden" name="tenant_id" value={t.tenant_id} />
            <input type="hidden" name="credit_inr" value="500" />
            <button className="btn btn-primary" type="submit">
              Unlock All Limits + ₹500
            </button>
          </form>
          <form action={`/api/tenants/${t.tenant_id}/impersonate`} method="POST" target="_blank">
            <button className="btn" type="submit">
              Open Workspace as Tenant ↗
            </button>
          </form>
        </div>
      </PageHead>

      {saved ? (
        <p className="notice" data-tone="info" style={{ marginBottom: 14 }}>
          <span>{saved}.</span>
        </p>
      ) : null}

      <dl className="metrics">
        <Metric label="Wallet Balance" value={rupees(t.wallet_balance_paise ?? 0)} note={t.billing_mode ?? "PREPAID"} />
        <Metric
          label="Active Plan"
          value={t.plan_name ?? t.plan_slug ?? "Pilot"}
          note={t.rate_per_minute_paise ? `${rupees(t.rate_per_minute_paise)}/min` : ""}
        />
        <Metric
          label="30d Revenue"
          value={rupees(detail.cogs_30d.revenue_paise)}
          note={`${detail.cogs_30d.calls} settled calls`}
        />
        <Metric
          label="30d COGS & Margin"
          value={percent(detail.cogs_30d.gross_margin_pct)}
          tone={detail.cogs_30d.gross_margin_pct >= 30 ? "ok" : "warn"}
          note={`COGS ${rupeesFromSubpaise(detail.cogs_30d.cogs_subpaise)}`}
        />
        <Metric
          label="Fact-Graph"
          value={fg ? `v${fg.version_number}` : "None"}
          tone={fg ? "ok" : "bad"}
          note={fg ? `${Object.keys(fg.entity_price_map ?? {}).length} items` : "Needs facts"}
        />
        <Metric
          label="AI Employees"
          value={String(detail.agents.length)}
          note={`${detail.agents.filter((a) => a.is_active).length} active`}
        />
      </dl>

      <div className="grid-2" style={{ marginTop: 22 }}>
        <section className="panel">
          <div className="panel-head">
            <h2>Wallet &amp; Commercial Plan</h2>
          </div>
          <div className="panel-body stack">
            <form action={creditAction} className="filters" style={{ marginBottom: 0 }}>
              <input type="hidden" name="tenant_id" value={t.tenant_id} />
              <div className="field" style={{ width: 150 }}>
                <label htmlFor="credit_inr">Credit Wallet (INR)</label>
                <input id="credit_inr" name="amount_inr" type="number" min={10} step={50} defaultValue={500} className="input mono" />
              </div>
              <button className="btn btn-primary" type="submit">
                + Credit Funds
              </button>
            </form>
            <form action={switchPlanAction} className="filters" style={{ marginBottom: 0 }}>
              <input type="hidden" name="tenant_id" value={t.tenant_id} />
              <div className="field" style={{ flex: 1 }}>
                <label htmlFor="plan_slug">Assign Commercial Plan</label>
                <select id="plan_slug" name="plan_slug" defaultValue={t.plan_slug ?? "pilot-payg"} className="select">
                  {plans.map((p) => (
                    <option key={p.slug} value={p.slug}>
                      {p.display_name} ({rupees(p.rate_per_minute_paise)}/min)
                    </option>
                  ))}
                </select>
              </div>
              <button className="btn" type="submit">
                Switch Plan
              </button>
            </form>
          </div>
        </section>

        <section className="panel">
          <div className="panel-head">
            <h2>Compliance, KYC &amp; Status</h2>
          </div>
          <div className="panel-body stack">
            {kycMeta ? (
              <div className="notice" data-tone="info">
                <span>
                  Customer submitted KYC ({String(kycMeta.entity_type ?? "BUSINESS")}): Tax ID{" "}
                  <strong className="mono">{String(kycMeta.tax_id ?? "—")}</strong>
                  {kycMeta.dlt_entity_id ? ` · DLT ${String(kycMeta.dlt_entity_id)}` : ""}
                </span>
              </div>
            ) : null}
            <form action={complianceAction} className="stack">
              <input type="hidden" name="tenant_id" value={t.tenant_id} />
              <div className="filters" style={{ marginBottom: 0 }}>
                <div className="field" style={{ width: 140 }}>
                  <label htmlFor="kyc_status">KYC Status</label>
                  <select id="kyc_status" name="kyc_status" defaultValue={t.kyc_status} className="select">
                    <option value="PENDING">PENDING</option>
                    <option value="VERIFIED">VERIFIED</option>
                    <option value="SUSPENDED">SUSPENDED</option>
                  </select>
                </div>
                <div className="field" style={{ width: 130 }}>
                  <label htmlFor="acct_status">Account</label>
                  <select id="acct_status" name="account_status" defaultValue={t.account_status} className="select">
                    <option value="ACTIVE">ACTIVE</option>
                    <option value="OFFBOARDED">OFFBOARDED</option>
                  </select>
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="a2p_ref">A2P Outbound Ref</label>
                  <input
                    id="a2p_ref"
                    name="a2p_declaration_ref"
                    defaultValue={t.a2p_declaration_ref ?? `VERIFIED-${t.slug.toUpperCase().slice(0, 14)}`}
                    className="input mono"
                  />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="dlt_id">DLT Entity ID</label>
                  <input id="dlt_id" name="dlt_entity_id" defaultValue={t.dlt_entity_id ?? ""} className="input mono" />
                </div>
              </div>
              <div className="row">
                <button className="btn btn-primary" type="submit">
                  Save Compliance &amp; Status
                </button>
              </div>
            </form>
          </div>
        </section>
      </div>

      <section className="section">
        <div className="section-head">
          <h2>Telephony &amp; Assigned DIDs</h2>
          {detail.available_dids.length === 0 ? (
            <form action={seedPoolAction}>
              <input type="hidden" name="tenant_id" value={t.tenant_id} />
              <button className="btn btn-small" type="submit">
                Seed Regional DID Pool
              </button>
            </form>
          ) : null}
        </div>
        <div className="panel">
          <div className="panel-body stack">
            {detail.available_dids.length > 0 ? (
              <form action={assignDidAction} className="filters" style={{ marginBottom: 0 }}>
                <input type="hidden" name="tenant_id" value={t.tenant_id} />
                <div className="field" style={{ flex: 1 }}>
                  <label htmlFor="did_assign">Assign Free Number from Pool</label>
                  <select id="did_assign" name="number_id" className="select mono">
                    {detail.available_dids.map((d) => (
                      <option key={d.number_id} value={d.number_id}>
                        {d.e164_number} · {d.telecom_circle} ({d.provider})
                      </option>
                    ))}
                  </select>
                </div>
                <button className="btn btn-primary" type="submit">
                  Assign DID to Tenant
                </button>
              </form>
            ) : null}
            {detail.assigned_numbers.length === 0 ? (
              <p className="muted">
                No dedicated DID assigned. Forwarding config: {t.carrier_operator ?? "Not configured"} (
                {t.forwarding_setup_method ?? "shared line"}).
              </p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Number</th>
                      <th>Type</th>
                      <th>Circle</th>
                      <th>Status</th>
                      <th className="num">Action</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.assigned_numbers.map((n) => (
                      <tr key={n.number_id}>
                        <td className="mono">{n.e164_number}</td>
                        <td>{n.number_type}</td>
                        <td>{n.telecom_circle}</td>
                        <td>
                          <Badge tone={n.status === "ACTIVE" ? "ok" : "warn"}>{n.status}</Badge>
                        </td>
                        <td className="num">
                          <form action={releaseDidAction}>
                            <input type="hidden" name="tenant_id" value={t.tenant_id} />
                            <input type="hidden" name="number_id" value={n.number_id} />
                            <button className="btn btn-small" type="submit">
                              Release
                            </button>
                          </form>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>AI Employees &amp; Verified Fact-Graph</h2>
        </div>
        <div className="stack">
          {detail.agents.length === 0 ? (
            <Empty title="No AI employees created yet">
              Use &ldquo;Open Workspace as Tenant&rdquo; above to help onboard this business.
            </Empty>
          ) : (
            detail.agents.map((a) => {
              const vc = a.voice_config ?? {};
              const langMode =
                String(vc.language_mode ?? "") === "STRICT" ||
                (a.supported_languages?.length ?? 0) <= 1 && String(vc.language_mode ?? "") !== "AUTO"
                  ? "STRICT"
                  : "AUTO";
              const emotion = String(vc.emotion ?? "WARM_FRIENDLY");
              const pace = String(typeof vc.pace === "number" ? vc.pace : 1);
              const bargeIn = vc.barge_in === false ? "false" : "true";
              const liveToolsJson = JSON.stringify(a.trigger_config?.live_tools ?? [], null, 2);
              return (
                <form key={a.agent_id} action={updateAgentAction} className="panel">
                  <input type="hidden" name="tenant_id" value={t.tenant_id} />
                  <input type="hidden" name="agent_id" value={a.agent_id} />
                  <div className="panel-head">
                    <h2>
                      {a.persona_name} — {a.name} ({a.role})
                    </h2>
                    <Badge tone={a.is_active ? "ok" : "neutral"}>{a.is_active ? "Active" : "Paused"}</Badge>
                  </div>
                  <div className="panel-body stack">
                    <div className="filters" style={{ marginBottom: 0 }}>
                      <div className="field">
                        <label>Persona</label>
                        <input name="persona_name" defaultValue={a.persona_name} className="input" required />
                      </div>
                      <div className="field">
                        <label>Title</label>
                        <input name="name" defaultValue={a.name} className="input" required />
                      </div>
                      <div className="field">
                        <label>Role</label>
                        <select name="role" defaultValue={a.role} className="select">
                          <option value="OUTBOUND_SALES">OUTBOUND_SALES</option>
                          <option value="INBOUND_RECEPTIONIST">INBOUND_RECEPTIONIST</option>
                          <option value="SPEED_TO_LEAD">SPEED_TO_LEAD</option>
                          <option value="FOLLOW_UP">FOLLOW_UP</option>
                          <option value="APPOINTMENT_REMINDER">APPOINTMENT_REMINDER</option>
                          <option value="FEEDBACK_RECOVERY">FEEDBACK_RECOVERY</option>
                        </select>
                      </div>
                      <div className="field">
                        <label>Primary Language</label>
                        <select name="primary_language" defaultValue={a.primary_language} className="select">
                          <option value="te-IN">Telugu (te-IN)</option>
                          <option value="hi-IN">Hindi (hi-IN)</option>
                          <option value="en-IN">English (en-IN)</option>
                        </select>
                      </div>
                      <div className="field">
                        <label>Language Mode</label>
                        <select name="language_mode" defaultValue={langMode} className="select">
                          <option value="AUTO">AUTO (Multilingual Switch)</option>
                          <option value="STRICT">STRICT (Locked)</option>
                        </select>
                      </div>
                      <div className="field">
                        <label>Emotion</label>
                        <select name="emotion" defaultValue={emotion} className="select">
                          <option value="WARM_FRIENDLY">Warm &amp; Friendly</option>
                          <option value="CALM_EMPATHETIC">Calm &amp; Empathetic</option>
                          <option value="CONFIDENT_CONSULTATIVE">Confident Consultative</option>
                          <option value="ENERGETIC_SALES">Energetic Sales</option>
                        </select>
                      </div>
                      <div className="field">
                        <label>Pace</label>
                        <select name="pace" defaultValue={pace} className="select">
                          <option value="0.9">0.9x</option>
                          <option value="1">1.0x</option>
                          <option value="1.08">1.08x</option>
                        </select>
                      </div>
                      <div className="field">
                        <label>Interruptions</label>
                        <select name="barge_in" defaultValue={bargeIn} className="select">
                          <option value="true">Enabled</option>
                          <option value="false">Disabled</option>
                        </select>
                      </div>
                      <div className="field">
                        <label>Status</label>
                        <select name="is_active" defaultValue={a.is_active ? "true" : "false"} className="select">
                          <option value="true">Active</option>
                          <option value="false">Paused</option>
                        </select>
                      </div>
                    </div>
                    <div className="field">
                      <label>System Instructions</label>
                      <textarea name="system_instructions" defaultValue={a.system_instructions} className="textarea" rows={2} />
                    </div>
                    <div className="field">
                      <label>Live HTTP Tool Connectors JSON</label>
                      <textarea name="live_tools_json" defaultValue={liveToolsJson} className="textarea mono" rows={3} />
                    </div>
                    <div>
                      <button className="btn btn-primary btn-small" type="submit">
                        Save Employee Override
                      </button>
                    </div>
                  </div>
                </form>
              );
            })
          )}

          <form action={createAgentAction} className="panel">
            <input type="hidden" name="tenant_id" value={t.tenant_id} />
            <div className="panel-head">
              <h2>+ Create New AI Employee</h2>
            </div>
            <div className="panel-body stack">
              <div className="filters" style={{ marginBottom: 0 }}>
                <div className="field">
                  <label>Persona</label>
                  <input name="persona_name" defaultValue="Kavya" className="input" required />
                </div>
                <div className="field">
                  <label>Title</label>
                  <input name="name" defaultValue="Outbound Voice Specialist" className="input" required />
                </div>
                <div className="field">
                  <label>Role</label>
                  <select name="role" defaultValue="OUTBOUND_SALES" className="select">
                    <option value="OUTBOUND_SALES">OUTBOUND_SALES</option>
                    <option value="INBOUND_RECEPTIONIST">INBOUND_RECEPTIONIST</option>
                    <option value="SPEED_TO_LEAD">SPEED_TO_LEAD</option>
                  </select>
                </div>
                <div className="field">
                  <label>Language</label>
                  <select name="primary_language" defaultValue="te-IN" className="select">
                    <option value="te-IN">Telugu (te-IN)</option>
                    <option value="hi-IN">Hindi (hi-IN)</option>
                    <option value="en-IN">English (en-IN)</option>
                  </select>
                </div>
                <div className="field">
                  <label>Mode</label>
                  <select name="language_mode" defaultValue="AUTO" className="select">
                    <option value="AUTO">AUTO (Multilingual)</option>
                    <option value="STRICT">STRICT (Locked)</option>
                  </select>
                </div>
                <div className="field">
                  <label>Gender</label>
                  <select name="gender" defaultValue="female" className="select">
                    <option value="female">Female</option>
                    <option value="male">Male</option>
                  </select>
                </div>
              </div>
              <div className="field">
                <label>System Instructions</label>
                <textarea
                  name="system_instructions"
                  defaultValue="Greet callers warmly, detect their language automatically, answer from verified facts, and offer help cleanly."
                  className="textarea"
                  rows={2}
                />
              </div>
              <div>
                <button className="btn btn-primary btn-small" type="submit">
                  Create AI Employee
                </button>
              </div>
            </div>
          </form>

          {fg ? (
            <div className="panel">
              <div className="panel-head">
                <h2>Active Verified Fact-Graph (v{fg.version_number})</h2>
                <span className="mono muted">{fg.strict_bargaining_policy}</span>
              </div>
              <div className="panel-body">
                <dl className="kv">
                  <dt>Verified Items</dt>
                  <dd className="mono">{Object.keys(fg.entity_price_map ?? {}).join(", ") || "None"}</dd>
                  <dt>Policies</dt>
                  <dd className="mono">
                    {Object.entries(fg.policy_claim_map ?? {})
                      .map(([k, v]) => `${k}=${String(v)}`)
                      .join(" · ") || "None"}
                  </dd>
                </dl>
              </div>
            </div>
          ) : null}
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Outbound Bulk Campaigns (Launch &amp; 24×7 Control)</h2>
        </div>
        <div className="stack">
          <form action={launchCampaignAction} className="panel">
            <input type="hidden" name="tenant_id" value={t.tenant_id} />
            <div className="panel-head">
              <h2>Launch Bulk Campaign Immediately</h2>
            </div>
            <div className="panel-body stack">
              <div className="filters" style={{ marginBottom: 0 }}>
                <div className="field" style={{ flex: 1 }}>
                  <label>Campaign Name</label>
                  <input name="name" defaultValue="Founder Live Plivo Test" className="input" required />
                </div>
                <div className="field" style={{ flex: 1 }}>
                  <label>Assign AI Employee</label>
                  <select name="agent_id" defaultValue={detail.agents[0]?.agent_id ?? ""} className="select">
                    <option value="">Default Active Employee</option>
                    {detail.agents.map((a) => (
                      <option key={a.agent_id} value={a.agent_id}>
                        {a.persona_name} ({a.primary_language})
                      </option>
                    ))}
                  </select>
                </div>
                <div className="field" style={{ width: 210 }}>
                  <label>Calling Window</label>
                  <select name="calling_window" defaultValue="ANYTIME_24X7" className="select">
                    <option value="ANYTIME_24X7">24/7 Anytime (Unrestricted)</option>
                    <option value="TRAI_09_21_IST">09:00–21:00 IST</option>
                  </select>
                </div>
              </div>
              <div className="field">
                <label>Numbers List (one per line: phone, name, optional note)</label>
                <textarea
                  name="leads_text"
                  rows={4}
                  placeholder={"+919848012345, Ravi, Interested in demo"}
                  className="textarea mono"
                  required
                />
              </div>
              <div>
                <button className="btn btn-primary btn-small" type="submit">
                  Launch &amp; Start Calling Now
                </button>
              </div>
            </div>
          </form>

          {detail.campaigns.length > 0 ? (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Campaign</th>
                    <th>Schedule</th>
                    <th>Status</th>
                    <th>Leads</th>
                    <th className="num">Controls</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.campaigns.map((c) => {
                    const isRunning = c.status === "RUNNING";
                    const is24x7 = c.calling_window === "ANYTIME_24X7";
                    return (
                      <tr key={c.campaign_id}>
                        <td>{c.name}</td>
                        <td className="mono">{is24x7 ? "ANYTIME_24X7" : "09:00–21:00 IST"}</td>
                        <td>
                          <Badge tone={isRunning ? "ok" : "warn"}>{c.status}</Badge>
                        </td>
                        <td className="mono">
                          {c.lead_count} leads · {c.answered_count} answered
                        </td>
                        <td className="num">
                          <div className="row" style={{ gap: 6, justifyContent: "flex-end" }}>
                            <form action={toggleCampaignAction}>
                              <input type="hidden" name="tenant_id" value={t.tenant_id} />
                              <input type="hidden" name="campaign_id" value={c.campaign_id} />
                              <input type="hidden" name="status" value={isRunning ? "PAUSED" : "RUNNING"} />
                              <button className="btn btn-small" type="submit">
                                {isRunning ? "Pause" : "Start"}
                              </button>
                            </form>
                            <form action={toggleCampaignAction}>
                              <input type="hidden" name="tenant_id" value={t.tenant_id} />
                              <input type="hidden" name="campaign_id" value={c.campaign_id} />
                              <input type="hidden" name="status" value={c.status} />
                              <input
                                type="hidden"
                                name="calling_window"
                                value={is24x7 ? "TRAI_09_21_IST" : "ANYTIME_24X7"}
                              />
                              <button className="btn btn-small" type="submit">
                                {is24x7 ? "Use 09–21" : "Force 24×7"}
                              </button>
                            </form>
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          ) : null}
        </div>
      </section>

      {detail.open_escalations.length > 0 ? (
        <section className="section">
          <div className="section-head">
            <h2>Open Needs-You Questions ({detail.open_escalations.length})</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Asked (IST)</th>
                  <th>Language</th>
                  <th>Question</th>
                  <th>Reply &amp; Promote to Facts</th>
                </tr>
              </thead>
              <tbody>
                {detail.open_escalations.map((esc) => (
                  <tr key={esc.escalation_id}>
                    <td className="mono">{dateTime(esc.created_at)}</td>
                    <td>{language(esc.caller_language)}</td>
                    <td style={{ whiteSpace: "normal" }}>{esc.question ?? "—"}</td>
                    <td>
                      <form action={replyEscAction} className="row" style={{ gap: 6 }}>
                        <input type="hidden" name="tenant_id" value={t.tenant_id} />
                        <input type="hidden" name="escalation_id" value={esc.escalation_id} />
                        <input name="reply_text" placeholder="Verified answer…" className="input" style={{ minWidth: 200 }} required />
                        <button className="btn btn-small btn-primary" type="submit">
                          Reply &amp; Save
                        </button>
                      </form>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>Recent Calls</h2>
          <Link href={`/calls?tenant=${encodeURIComponent(t.slug)}`}>All calls for {t.spoken_brand_name}</Link>
        </div>
        {detail.recent_calls.length === 0 ? (
          <Empty title="No calls yet">Calls for this tenant will appear here.</Empty>
        ) : (
          <CallsTable calls={detail.recent_calls} />
        )}
      </section>

      {detail.recent_ledger.length > 0 ? (
        <section className="section">
          <div className="section-head">
            <h2>Wallet Ledger (Latest 15 Entries)</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Time (IST)</th>
                  <th>Type</th>
                  <th>Debit → Credit</th>
                  <th className="num">Amount</th>
                  <th className="num">Balance After</th>
                </tr>
              </thead>
              <tbody>
                {detail.recent_ledger.map((entry) => (
                  <tr key={entry.entry_id}>
                    <td className="mono">{dateTime(entry.created_at)}</td>
                    <td className="mono">{entry.reference_type}</td>
                    <td className="mono muted">
                      {entry.debit_account} → {entry.credit_account}
                    </td>
                    <td className="num mono">{rupees(entry.amount_paise)}</td>
                    <td className="num mono">{rupees(entry.balance_after_paise)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </>
  );
}
