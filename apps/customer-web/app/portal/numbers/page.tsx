import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { CopyDidBox } from "@/components/copy-did-box";
import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  claimPoolNumber,
  configureForwarding,
  getTelephonyOverview,
  listAgents,
  registerByocNumber,
  releaseNumber,
  updateNumberAgent,
} from "@/lib/customer-api";
import { formatRupeesFromPaise } from "@/lib/format";

export const dynamic = "force-dynamic";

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
  if (!ok) redirect(`/portal/numbers?error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  revalidatePath("/portal/campaigns");
  redirect("/portal/numbers?saved=claimed");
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
  if (!ok) redirect(`/portal/numbers?error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?saved=bound");
}

async function releaseNumberAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  if (numberId) {
    await releaseNumber(numberId).catch(() => undefined);
  }
  revalidatePath("/portal/numbers");
  revalidatePath("/portal/campaigns");
  redirect("/portal/numbers?saved=released");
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
  if (!ok) redirect(`/portal/numbers?error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?saved=forwarding");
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
  if (!ok) redirect(`/portal/numbers?error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  revalidatePath("/portal/campaigns");
  redirect("/portal/numbers?saved=byoc");
}

export default async function NumbersPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; saved?: string }>;
}) {
  const { error, saved } = await searchParams;
  const [overviewRes, agentsRes] = await Promise.all([
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listAgents()),
  ]);

  const overview = overviewRes.data;
  const agents = agentsRes.data ?? [];
  const assigned = overview?.assigned_numbers ?? [];
  const pool = overview?.available_pool ?? [];
  const forwarding = overview?.forwarding;
  const byocTrunks = overview?.byoc_trunks ?? [];

  return (
    <>
      <PageHeader
        title="Step 4: Phone Numbers, Call Forwarding & BYOC SIP"
        subtitle="Get a virtual Indian number from stock, forward your existing business phone (DoT-compliant), or bring your own Exotel/Plivo/Tata/Airtel SIP trunk and bind each number to an AI agent."
      >
        <Link className="btn btn-primary" href="/portal/campaigns">
          Next: Step 5 — Bulk Campaigns →
        </Link>
      </PageHeader>

      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved === "claimed" ? <p className="notice">Phone number claimed and linked to your business.</p> : null}
      {saved === "bound" ? <p className="notice">Updated which AI agent answers this phone number.</p> : null}
      {saved === "released" ? <p className="notice">Number released back cleanly.</p> : null}
      {saved === "forwarding" ? (
        <p className="notice">Call forwarding operator and AI receptionist saved.</p>
      ) : null}
      {saved === "byoc" ? (
        <p className="notice">BYOC SIP trunk and number registered for inbound &amp; outbound calling.</p>
      ) : null}

      {overviewRes.error ? <ErrorNotice error={overviewRes.error} /> : null}

      <section className="card" style={{ display: "grid", gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>Your Active Phone Numbers &amp; Agent Routing</h2>
        {assigned.length === 0 ? (
          <EmptyState
            title="No dedicated phone numbers attached yet"
            detail="Claim an instant city DID below, configure DoT-compliant call forwarding on your mobile, or connect your own SIP trunk."
          />
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Number (E.164)</th>
                  <th>Type &amp; Circle</th>
                  <th>Carrier &amp; Rental</th>
                  <th>Status</th>
                  <th>Answering AI Agent</th>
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
                    <td>
                      <div>{num.provider ?? "PLIVO"}</div>
                      <div className="mono muted" style={{ fontSize: 12 }}>
                        {num.monthly_rental_cost_paise ? `${formatRupeesFromPaise(num.monthly_rental_cost_paise)}/mo` : "BYOC / Included"}
                      </div>
                    </td>
                    <td>
                      <StatusPill status={num.status} />
                    </td>
                    <td>
                      <form action={bindAgentAction} className="row" style={{ gap: 6 }}>
                        <input type="hidden" name="number_id" value={num.number_id} />
                        <select
                          name="agent_id"
                          defaultValue={num.assigned_agent_id ?? ""}
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                        >
                          <option value="">Latest Active Agent (Auto)</option>
                          {agents.map((a) => (
                            <option key={a.agent_id} value={a.agent_id}>
                              {a.name} ({a.primary_language})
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

      <section className="card" style={{ display: "grid", gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>Option 1: Claim an Instant Indian DID / Virtual Number</h2>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Pick a ready regional number from Arohha&apos;s verified carrier stock and route incoming/outbound calls to any
          AI agent immediately.
        </p>
        {pool.length === 0 ? (
          <p className="notice">
            No unassigned stock DIDs available right now. Use Option 2 (Call Forwarding) or Option 3 (BYOC SIP) below,
            or seed numbers in Control Room → Carrier fleet.
          </p>
        ) : (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Available Number</th>
                  <th>Type</th>
                  <th>Telecom Circle</th>
                  <th>Carrier</th>
                  <th>Claim &amp; Assign Agent</th>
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
                    <td className="mono">{item.provider}</td>
                    <td>
                      <form action={claimNumberAction} className="row" style={{ gap: 8 }}>
                        <input type="hidden" name="number_id" value={item.number_id} />
                        <select
                          name="agent_id"
                          defaultValue={agents[0]?.agent_id ?? ""}
                          style={{ padding: "6px 8px", borderRadius: 6, border: "1px solid var(--border)" }}
                        >
                          <option value="">Auto (Default Agent)</option>
                          {agents.map((a) => (
                            <option key={a.agent_id} value={a.agent_id}>
                              {a.name} ({a.primary_language})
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

      <section className="card" style={{ display: "grid", gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>
          Option 2: Forward Your Existing Business Mobile (DoT April 2024 Compliant)
        </h2>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Keep your existing customer phone number. Indian operators discontinued USSD (*401# / *21*) forwarding under
          DoT rules — enable <strong>Conditional Forwarding (When Busy / Unanswered)</strong> in your phone settings
          or carrier app (MyJio / Airtel Thanks / Vi) to our ingress number below:
        </p>

        <CopyDidBox didNumber={forwarding?.shared_ingress_did ?? "+914047362900"} />

        <div className="muted" style={{ fontSize: 13 }}>
          <strong>How to activate on Android / iOS:</strong> Phone App → Settings → Calling Accounts / Supplementary
          Services → Call Forwarding → Forward when busy / unanswered → paste{" "}
          <span className="mono">{forwarding?.shared_ingress_did ?? "+914047362900"}</span>.
        </div>

        <form action={saveForwardingAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Mobile Carrier Operator</span>
              <select name="carrier_operator" defaultValue={forwarding?.carrier_operator ?? "JIO"}>
                <option value="JIO">Jio</option>
                <option value="AIRTEL">Airtel</option>
                <option value="VI">Vi (Vodafone Idea)</option>
                <option value="BSNL">BSNL</option>
              </select>
            </label>
            <label className="field">
              <span>Activation Method</span>
              <select
                name="forwarding_setup_method"
                defaultValue={forwarding?.forwarding_setup_method ?? "NATIVE_OS_SETTINGS"}
              >
                <option value="NATIVE_OS_SETTINGS">Phone Call Settings (Android / iOS)</option>
                <option value="CARRIER_APP">MyJio / Airtel Thanks / Vi App</option>
                <option value="DEDICATED_DID">Dedicated DID Purchase</option>
              </select>
            </label>
            <label className="field">
              <span>AI Agent Answering Forwarded Calls</span>
              <select name="agent_id" defaultValue={forwarding?.forwarding_agent_id ?? ""}>
                <option value="">Latest Active Agent (Auto)</option>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name} ({a.primary_language})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div>
            <button className="btn btn-primary" type="submit">
              Save Call Forwarding Routing
            </button>
          </div>
        </form>
      </section>

      <section className="card" style={{ display: "grid", gap: 12 }}>
        <h2 style={{ margin: 0, fontSize: 16 }}>Option 3: Bring Your Own Carrier (BYOC — Exotel / Plivo / Tata / Airtel)</h2>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Already have an enterprise SIP trunk or DID with Exotel vSIP, Plivo, Vobiz, Tata Tele, or Airtel IQ? Connect it
          directly to route calls through your own carrier contract.
        </p>

        <form action={registerByocAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Your Carrier Number (E.164)</span>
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
              <span>Bind AI Agent</span>
              <select name="agent_id" defaultValue={agents[0]?.agent_id ?? ""}>
                <option value="">Latest Active Agent (Auto)</option>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name} ({a.primary_language})
                  </option>
                ))}
              </select>
            </label>
          </div>
          <div>
            <button className="btn btn-primary" type="submit">
              Connect BYOC Number &amp; SIP Trunk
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
    </>
  );
}
