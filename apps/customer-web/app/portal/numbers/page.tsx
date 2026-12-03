import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { CopyDidBox } from "@/components/copy-did-box";
import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  claimPoolNumber,
  configureForwarding,
  getForwardingDiagnostics,
  getMe,
  getTelephonyOverview,
  listAgents,
  registerByocNumber,
  releaseNumber,
  submitKyc,
  updateNumberAgent,
} from "@/lib/customer-api";
import { formatDateTimeIST, formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

const TABS = [
  { id: "active", label: "Active Numbers" },
  { id: "buy", label: "Get a Number & KYC" },
  { id: "forward", label: "Forward Existing Phone" },
  { id: "byoc", label: "BYOC SIP (Enterprise)" },
] as const;

type TabId = (typeof TABS)[number]["id"];

async function claimNumberAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  let ok = false;
  let errMsg = "Could not claim phone number.";
  try {
    await claimPoolNumber({ number_id: numberId, agent_id: agentId || null });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) redirect(`/portal/numbers?tab=buy&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=claimed");
}

async function bindAgentAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  let ok = false;
  let errMsg = "Could not update number routing.";
  try {
    await updateNumberAgent(numberId, { agent_id: agentId || null });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) redirect(`/portal/numbers?tab=active&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=bound");
}

async function releaseNumberAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  if (numberId) {
    await releaseNumber(numberId).catch(() => undefined);
  }
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=released");
}

async function saveForwardingAction(form: FormData) {
  "use server";
  const carrier = String(form.get("carrier_operator") ?? "JIO").trim();
  const method = String(form.get("forwarding_setup_method") ?? "NATIVE_OS_SETTINGS").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  let ok = false;
  let errMsg = "Could not save call forwarding configuration.";
  try {
    await configureForwarding({
      carrier_operator: carrier,
      forwarding_setup_method: method,
      agent_id: agentId || null,
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) redirect(`/portal/numbers?tab=forward&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=forward&saved=forwarding");
}

async function registerByocAction(form: FormData) {
  "use server";
  let ok = false;
  let errMsg = "Could not register BYOC SIP number.";
  try {
    await registerByocNumber({
      e164_number: String(form.get("e164_number") ?? "").trim(),
      provider: String(form.get("provider") ?? "EXOTEL_VSIP").trim(),
      telecom_circle: String(form.get("telecom_circle") ?? "Telangana").trim(),
      sip_address: String(form.get("sip_address") ?? "").trim(),
      auth_username: String(form.get("auth_username") ?? "").trim() || null,
      direction: String(form.get("direction") ?? "BOTH").trim(),
      agent_id: String(form.get("agent_id") ?? "").trim() || null,
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) redirect(`/portal/numbers?tab=byoc&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=byoc");
}

async function submitKycAction(form: FormData) {
  "use server";
  let ok = false;
  let errMsg = "Could not submit verification details.";
  try {
    await submitKyc({
      entity_type: String(form.get("entity_type") ?? "BUSINESS") as "INDIVIDUAL" | "BUSINESS",
      legal_business_name: String(form.get("legal_business_name") ?? "").trim(),
      tax_id: String(form.get("tax_id") ?? "").trim(),
      dlt_entity_id: String(form.get("dlt_entity_id") ?? "").trim() || null,
      acceptable_use_accepted: form.get("acceptable_use_accepted") === "on",
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) redirect(`/portal/numbers?tab=buy&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  revalidatePath("/portal");
  redirect("/portal/numbers?tab=buy&saved=kyc");
}

export default async function NumbersPage({
  searchParams,
}: {
  searchParams: Promise<{ tab?: string; error?: string; saved?: string }>;
}) {
  const { tab: rawTab, error, saved } = await searchParams;
  const tab: TabId = TABS.some((t) => t.id === rawTab) ? (rawTab as TabId) : "active";

  const [overviewRes, agentsRes, meRes, fwdDiagRes] = await Promise.all([
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listAgents()),
    tryLoad(() => getMe()),
    tab === "forward"
      ? tryLoad(() => getForwardingDiagnostics())
      : Promise.resolve({ data: null, error: null }),
  ]);

  const overview = overviewRes.data;
  const agents = agentsRes.data ?? [];
  const me = meRes.data;
  const fwdDiag = fwdDiagRes.data;
  const assigned = overview?.assigned_numbers ?? [];
  const pool = overview?.available_pool ?? [];
  const forwarding = overview?.forwarding;
  const byocTrunks = overview?.byoc_trunks ?? [];

  return (
    <>
      <PageHeader
        title="Phone Numbers & Verification"
        subtitle="Claim a dedicated Indian number, forward your existing business mobile, or connect an enterprise SIP trunk."
      >
        {me ? <StatusPill status={me.kyc_status} /> : null}
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved === "claimed" ? (
        <p className="notice" data-tone="ok">
          Phone number claimed and linked to your AI employee.
        </p>
      ) : null}
      {saved === "bound" ? (
        <p className="notice" data-tone="ok">
          Updated which AI employee answers this phone number.
        </p>
      ) : null}
      {saved === "released" ? (
        <p className="notice" data-tone="ok">
          Number released cleanly.
        </p>
      ) : null}
      {saved === "forwarding" ? (
        <p className="notice" data-tone="ok">
          Call forwarding carrier and AI receptionist saved.
        </p>
      ) : null}
      {saved === "byoc" ? (
        <p className="notice" data-tone="ok">
          BYOC SIP trunk and number connected.
        </p>
      ) : null}
      {saved === "kyc" ? (
        <p className="notice" data-tone="ok">
          Business verification details submitted. Our compliance team will activate external calling shortly.
        </p>
      ) : null}

      {overviewRes.error ? <ErrorNotice error={overviewRes.error} /> : null}

      <nav className="tabs" aria-label="Phone number setup options">
        {TABS.map((t) => (
          <Link
            key={t.id}
            href={`/portal/numbers?tab=${t.id}`}
            className="tab-link"
            aria-current={tab === t.id ? "page" : undefined}
          >
            {t.label}
          </Link>
        ))}
      </nav>

      {tab === "active" ? (
        <section className="card" style={{ display: "grid", gap: 12 }}>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Your Active Phone Numbers</h2>
            <Link className="btn btn-primary" href="/portal/numbers?tab=buy">
              + Get a Number
            </Link>
          </div>
          {assigned.length === 0 ? (
            <EmptyState
              title="No dedicated number attached yet"
              detail="Test calls use a shared line automatically. Claim an Indian DID or configure call forwarding whenever you are ready to go live."
            />
          ) : (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Number</th>
                    <th>Type &amp; Circle</th>
                    <th>Rental</th>
                    <th>Status</th>
                    <th>Answering Employee</th>
                    <th>Action</th>
                  </tr>
                </thead>
                <tbody>
                  {assigned.map((num) => (
                    <tr key={num.number_id}>
                      <td className="mono">
                        <strong>{num.e164_number}</strong>
                      </td>
                      <td>
                        <div>{num.number_type}</div>
                        <div className="muted" style={{ fontSize: 12 }}>
                          {num.telecom_circle}
                        </div>
                      </td>
                      <td className="mono">
                        {num.monthly_rental_cost_paise
                          ? `${formatRupeesFromPaise(num.monthly_rental_cost_paise)}/mo`
                          : "Included"}
                      </td>
                      <td>
                        <StatusPill status={num.status} />
                      </td>
                      <td>
                        <form action={bindAgentAction} className="row" style={{ gap: 6 }}>
                          <input type="hidden" name="number_id" value={num.number_id} />
                          <select
                            name="agent_id"
                            aria-label={`Answering employee for ${num.e164_number}`}
                            defaultValue={num.assigned_agent_id ?? ""}
                            style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                          >
                            <option value="">Default Active Employee</option>
                            {agents.map((a) => (
                              <option key={a.agent_id} value={a.agent_id}>
                                {a.persona_name} — {a.name} ({a.primary_language})
                              </option>
                            ))}
                          </select>
                          <button className="btn" type="submit">
                            Assign
                          </button>
                        </form>
                      </td>
                      <td>
                        <form action={releaseNumberAction}>
                          <input type="hidden" name="number_id" value={num.number_id} />
                          <button className="btn" type="submit">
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
        </section>
      ) : null}

      {tab === "buy" ? (
        <div style={{ display: "grid", gap: 16 }}>
          <section className="card" style={{ marginBottom: 0, display: "grid", gap: 12 }}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 16 }}>Business KYC &amp; Calling Verification</h2>
                <div className="muted" style={{ fontSize: 13 }}>
                  Required by Indian telecom rules to activate live outbound lead calling and dedicated numbers.
                </div>
              </div>
              {me ? <StatusPill status={me.kyc_status} /> : null}
            </div>

            {me?.kyc_status === "VERIFIED" ? (
              <p className="notice" data-tone="ok" style={{ marginBottom: 0 }}>
                Your business verification is complete and live outbound calling is enabled.
              </p>
            ) : (
              <form action={submitKycAction} style={{ display: "grid", gap: 12 }}>
                {me?.kyc_submitted ? (
                  <p className="notice" data-tone="warn" style={{ marginBottom: 0 }}>
                    Verification submitted and under review. You can update details below if needed.
                  </p>
                ) : null}
                <div className="form-grid">
                  <label className="field">
                    <span>Account Type</span>
                    <select name="entity_type" defaultValue="BUSINESS">
                      <option value="BUSINESS">Business / Clinic / Institute</option>
                      <option value="INDIVIDUAL">Individual / Sole Proprietor</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Registered Legal Name</span>
                    <input
                      name="legal_business_name"
                      defaultValue={me?.legal_business_name ?? ""}
                      placeholder="Smile Dental Care Pvt Ltd"
                      required
                    />
                  </label>
                  <label className="field">
                    <span>PAN or GSTIN</span>
                    <input name="tax_id" placeholder="ABCDE1234F / 36ABCDE1234F1Z5" required />
                  </label>
                  <label className="field">
                    <span>TRAI DLT Entity ID (optional)</span>
                    <input
                      name="dlt_entity_id"
                      defaultValue={me?.dlt_entity_id ?? ""}
                      placeholder="1101XXXXXXXXXXXX"
                    />
                  </label>
                </div>
                <label className="row" style={{ gap: 8, fontSize: 13 }}>
                  <input type="checkbox" name="acceptable_use_accepted" required />
                  <span>
                    I confirm calls will only contact people who enquired, consented, or transacted with my business
                    (no scraped or bought lists).
                  </span>
                </label>
                <div>
                  <button className="btn btn-primary" type="submit">
                    Submit Verification
                  </button>
                </div>
              </form>
            )}
          </section>

          <section className="card" style={{ marginBottom: 0, display: "grid", gap: 12 }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Available Regional Numbers</h2>
            {pool.length === 0 ? (
              <p className="notice" data-tone="warn" style={{ marginBottom: 0 }}>
                No unassigned numbers are in the instant pool right now. Use &ldquo;Forward Existing Phone&rdquo; or
                check back shortly.
              </p>
            ) : (
              <div className="table-wrap">
                <table className="table">
                  <thead>
                    <tr>
                      <th>Number</th>
                      <th>Type</th>
                      <th>Circle</th>
                      <th>Assign AI Employee</th>
                    </tr>
                  </thead>
                  <tbody>
                    {pool.map((item) => (
                      <tr key={item.number_id}>
                        <td className="mono">
                          <strong>{item.e164_number}</strong>
                        </td>
                        <td>{item.number_type}</td>
                        <td>{item.telecom_circle}</td>
                        <td>
                          <form action={claimNumberAction} className="row" style={{ gap: 8 }}>
                            <input type="hidden" name="number_id" value={item.number_id} />
                            <select
                              name="agent_id"
                              aria-label={`Answering employee for ${item.e164_number}`}
                              defaultValue={agents[0]?.agent_id ?? ""}
                              style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                            >
                              <option value="">Default Employee</option>
                              {agents.map((a) => (
                                <option key={a.agent_id} value={a.agent_id}>
                                  {a.persona_name} ({a.primary_language})
                                </option>
                              ))}
                            </select>
                            <button className="btn btn-primary" type="submit">
                              Claim Number
                            </button>
                          </form>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>
      ) : null}

      {tab === "forward" ? (
        <div style={{ display: "grid", gap: 16 }}>
          <section className="card" style={{ display: "grid", gap: 12 }}>
            <h2 style={{ margin: 0, fontSize: 16 }}>Forward Your Existing Business Mobile</h2>
            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              Keep your customer-facing mobile number. Under Indian DoT rules, activate Conditional Call Forwarding
              (When Busy / Unanswered) inside your Phone app settings or carrier app (MyJio / Airtel Thanks / Vi) to:
            </p>

            <CopyDidBox didNumber={forwarding?.shared_ingress_did ?? "+914047362900"} />

            <div className="muted" style={{ fontSize: 13 }}>
              <strong>3-Tap Guide:</strong> Phone App → Settings → Calling Accounts / Call Forwarding → Forward when
              busy / unanswered → paste{" "}
              <span className="mono">{forwarding?.shared_ingress_did ?? "+914047362900"}</span>.
            </div>

            <form action={saveForwardingAction} style={{ display: "grid", gap: 12 }}>
              <div className="form-grid">
                <label className="field">
                  <span>Mobile Carrier</span>
                  <select name="carrier_operator" defaultValue={forwarding?.carrier_operator ?? "JIO"}>
                    <option value="JIO">Jio</option>
                    <option value="AIRTEL">Airtel</option>
                    <option value="VI">Vi (Vodafone Idea)</option>
                    <option value="BSNL">BSNL</option>
                  </select>
                </label>
                <label className="field">
                  <span>Setup Method</span>
                  <select
                    name="forwarding_setup_method"
                    defaultValue={forwarding?.forwarding_setup_method ?? "NATIVE_OS_SETTINGS"}
                  >
                    <option value="NATIVE_OS_SETTINGS">Phone Call Settings (Android / iOS)</option>
                    <option value="CARRIER_APP">MyJio / Airtel Thanks / Vi App</option>
                  </select>
                </label>
                <label className="field">
                  <span>AI Receptionist Answering Forwarded Calls</span>
                  <select name="agent_id" defaultValue={forwarding?.forwarding_agent_id ?? ""}>
                    <option value="">Default Active Employee</option>
                    {agents.map((a) => (
                      <option key={a.agent_id} value={a.agent_id}>
                        {a.persona_name} — {a.name} ({a.primary_language})
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <div>
                <button className="btn btn-primary" type="submit">
                  Save Forwarding Settings
                </button>
              </div>
            </form>
          </section>

          <section className="card" style={{ display: "grid", gap: 12 }}>
            <div className="row" style={{ justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
              <h3 style={{ margin: 0, fontSize: 15 }}>Call Forwarding Live Diagnostics</h3>
              <StatusPill
                status={
                  (fwdDiag?.forwarding_verified ?? forwarding?.forwarding_verified)
                    ? "VERIFIED"
                    : "PENDING_FIRST_CALL"
                }
              />
            </div>

            <div className="kpi-grid">
              <div style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)" }}>
                <div className="muted" style={{ fontSize: 12 }}>Owner Mobile (Diversion Key)</div>
                <strong className="mono">{fwdDiag?.owner_mobile_e164 ?? forwarding?.owner_mobile_e164 ?? "Not set"}</strong>
              </div>
              <div style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)" }}>
                <div className="muted" style={{ fontSize: 12 }}>Assigned Inbound Receptionist</div>
                <strong>{fwdDiag?.forwarding_agent_name ?? "Default Active Employee"}</strong>
              </div>
              <div style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)" }}>
                <div className="muted" style={{ fontSize: 12 }}>Diverted Calls Handled</div>
                <strong>
                  {fwdDiag?.diverted_calls_total ?? 0} total ({fwdDiag?.diverted_calls_resolved ?? 0} resolved)
                </strong>
              </div>
              <div style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)" }}>
                <div className="muted" style={{ fontSize: 12 }}>Last Forwarded Call (IST)</div>
                <strong className="mono">
                  {fwdDiag?.last_diverted_call_at ? formatDateTimeIST(fwdDiag.last_diverted_call_at) : "None yet"}
                </strong>
              </div>
            </div>

            {(() => {
              const did = (forwarding?.shared_ingress_did ?? "+914047362900").replace(/\s+/g, "");
              const did10 = did.startsWith("+91") ? did.slice(3) : did;
              const carrier = (fwdDiag?.carrier_operator ?? forwarding?.carrier_operator ?? "JIO").toUpperCase();
              const isJio = carrier === "JIO";
              return (
                <div style={{ padding: 12, borderRadius: 8, border: "1px solid var(--border)", fontSize: 13, display: "grid", gap: 6 }}>
                  <strong>Quick Carrier Dial Codes ({carrier})</strong>
                  <div className="mono" style={{ fontSize: 12 }}>
                    Always forward: <strong>{isJio ? `*401*${did10}` : `**21*${did}#`}</strong>
                    {" · "}When busy: <strong>{isJio ? `*405*${did10}` : `**67*${did}#`}</strong>
                    {" · "}When unanswered: <strong>{isJio ? `*403*${did10}` : `**61*${did}#`}</strong>
                    {" · "}Turn off: <strong>{isJio ? "*413" : "##002#"}</strong>
                  </div>
                  <div className="muted" style={{ fontSize: 12 }}>
                    <strong>3-Step Live Check:</strong> (1) Dial the forwarding code from your registered business mobile{" "}
                    <span className="mono">{fwdDiag?.owner_mobile_e164 ?? forwarding?.owner_mobile_e164 ?? ""}</span>.{" "}
                    (2) Ring that mobile from a friend&apos;s phone so the carrier diverts the call via SIP{" "}
                    <code>Diversion</code>/<code>History-Info</code>. (3) Once your AI receptionist answers, status flips to{" "}
                    <strong>VERIFIED</strong> automatically.
                  </div>
                </div>
              );
            })()}
          </section>
        </div>
      ) : null}

      {tab === "byoc" ? (
        <section className="card" style={{ display: "grid", gap: 12 }}>
          <h2 style={{ margin: 0, fontSize: 16 }}>Bring Your Own Carrier (BYOC SIP)</h2>
          <p className="muted" style={{ margin: 0, fontSize: 13 }}>
            Connect an existing Exotel vSIP, Plivo, Vobiz, Tata Tele, or Airtel IQ SIP trunk directly.
          </p>

          <form action={registerByocAction} style={{ display: "grid", gap: 12 }}>
            <div className="form-grid">
              <label className="field">
                <span>Carrier Number (E.164)</span>
                <input name="e164_number" placeholder="+914041234567" required />
              </label>
              <label className="field">
                <span>SIP Carrier</span>
                <select name="provider" defaultValue="EXOTEL_VSIP">
                  <option value="EXOTEL_VSIP">Exotel vSIP</option>
                  <option value="PLIVO">Plivo</option>
                  <option value="VOBIZ">Vobiz</option>
                  <option value="TATA_TELE">Tata Tele</option>
                  <option value="AIRTEL_IQ">Airtel IQ</option>
                  <option value="BYOT">Custom SIP (BYOT)</option>
                </select>
              </label>
              <label className="field">
                <span>Telecom Circle</span>
                <input name="telecom_circle" defaultValue="Telangana" required />
              </label>
              <label className="field">
                <span>SIP Trunk Host / URI</span>
                <input name="sip_address" placeholder="sip.exotel.com" required />
              </label>
              <label className="field">
                <span>SIP Auth Username (Optional)</span>
                <input name="auth_username" placeholder="tenant_sip_user" />
              </label>
              <label className="field">
                <span>Bind AI Employee</span>
                <select name="agent_id" defaultValue={agents[0]?.agent_id ?? ""}>
                  <option value="">Default Active Employee</option>
                  {agents.map((a) => (
                    <option key={a.agent_id} value={a.agent_id}>
                      {a.persona_name} ({a.primary_language})
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <div>
              <button className="btn btn-primary" type="submit">
                Connect BYOC SIP Trunk
              </button>
            </div>
          </form>

          {byocTrunks.length > 0 ? (
            <div className="table-wrap">
              <table className="table">
                <thead>
                  <tr>
                    <th>Trunk Name</th>
                    <th>Provider</th>
                    <th>SIP Address</th>
                    <th>Direction</th>
                    <th>Health</th>
                  </tr>
                </thead>
                <tbody>
                  {byocTrunks.map((t) => (
                    <tr key={t.trunk_id}>
                      <td className="mono">{t.name}</td>
                      <td>{t.provider}</td>
                      <td className="mono">{t.sip_address}</td>
                      <td>{t.direction}</td>
                      <td>
                        <StatusPill status={t.health_status} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : null}
        </section>
      ) : null}
    </>
  );
}
