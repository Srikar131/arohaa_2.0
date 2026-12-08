import {
  ArrowRight,
  CheckCircle,
  DeviceMobile,
  HardDrives,
  IdentificationCard,
  Phone,
  PhoneIncoming,
  SealCheck,
  SimCard,
  WarningCircle,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { CopyDidBox } from "@/components/copy-did-box";
import {
  EmptyState,
  ErrorNotice,
  PageHeader,
  Panel,
  StatusPill,
  tryLoad,
} from "@/components/portal-ui";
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
import {
  formatPhone,
  formatRelativeIST,
  formatRupeesFromPaise,
  humanizeStatus,
  languageName,
} from "@/lib/format";

export const dynamic = "force-dynamic";

const TABS = [
  { id: "active", label: "Your numbers" },
  { id: "buy", label: "Get a number" },
  { id: "forward", label: "Forward your mobile" },
  { id: "byoc", label: "Your own SIP line" },
] as const;

type TabId = (typeof TABS)[number]["id"];

const CARRIERS: Record<string, string> = {
  JIO: "Jio",
  AIRTEL: "Airtel",
  VI: "Vi",
  BSNL: "BSNL",
};

const NUMBER_TYPES: Record<string, string> = {
  DEDICATED_CITY_DID: "City landline",
  DEDICATED_MOBILE_VMN: "Mobile number",
  SHARED_INGRESS_DID: "Shared line",
};

const PROVIDERS: Record<string, string> = {
  EXOTEL_VSIP: "Exotel vSIP",
  PLIVO: "Plivo",
  VOBIZ: "Vobiz",
  TATA_TELE: "Tata Tele",
  AIRTEL_IQ: "Airtel IQ",
  BYOT: "Other SIP provider",
};

const DIRECTIONS: Record<string, string> = {
  INBOUND: "incoming only",
  OUTBOUND: "outgoing only",
  BOTH: "incoming and outgoing",
};

function numberTypeLabel(type: string | undefined) {
  if (!type) return null;
  return NUMBER_TYPES[type] ?? humanizeStatus(type);
}

function mobileText(e164: string | null | undefined) {
  return e164 ? formatPhone(e164) : "Not set yet";
}

function failure(err: unknown, fallback: string) {
  return err instanceof Error && err.message ? err.message : fallback;
}

async function claimNumberAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  let errMsg: string | null = null;
  try {
    await claimPoolNumber({ number_id: numberId, agent_id: agentId || null });
  } catch (err) {
    errMsg = failure(
      err,
      "We could not claim that number. It may have just been taken, so pick another.",
    );
  }
  if (errMsg)
    redirect(`/portal/numbers?tab=buy&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=claimed");
}

async function bindAgentAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  let errMsg: string | null = null;
  try {
    await updateNumberAgent(numberId, { agent_id: agentId || null });
  } catch (err) {
    errMsg = failure(
      err,
      "We could not change who answers this number. Try again.",
    );
  }
  if (errMsg)
    redirect(`/portal/numbers?tab=active&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=bound");
}

async function releaseNumberAction(form: FormData) {
  "use server";
  const numberId = String(form.get("number_id") ?? "").trim();
  let errMsg: string | null = numberId ? null : "Choose a number to release.";
  if (numberId) {
    try {
      await releaseNumber(numberId);
    } catch (err) {
      errMsg = failure(err, "We could not release that number. Try again.");
    }
  }
  if (errMsg)
    redirect(`/portal/numbers?tab=active&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=released");
}

async function saveForwardingAction(form: FormData) {
  "use server";
  const carrier = String(form.get("carrier_operator") ?? "JIO").trim();
  const method = String(
    form.get("forwarding_setup_method") ?? "NATIVE_OS_SETTINGS",
  ).trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  let errMsg: string | null = null;
  try {
    await configureForwarding({
      carrier_operator: carrier,
      forwarding_setup_method: method,
      agent_id: agentId || null,
    });
  } catch (err) {
    errMsg = failure(
      err,
      "We could not save your forwarding settings. Try again.",
    );
  }
  if (errMsg)
    redirect(`/portal/numbers?tab=forward&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=forward&saved=forwarding");
}

async function registerByocAction(form: FormData) {
  "use server";
  let errMsg: string | null = null;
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
  } catch (err) {
    errMsg = failure(
      err,
      "We could not connect that SIP line. Check the number and the SIP host.",
    );
  }
  if (errMsg)
    redirect(`/portal/numbers?tab=byoc&error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/numbers");
  redirect("/portal/numbers?tab=active&saved=byoc");
}

async function submitKycAction(form: FormData) {
  "use server";
  let errMsg: string | null = null;
  try {
    await submitKyc({
      entity_type: String(form.get("entity_type") ?? "BUSINESS") as
        "INDIVIDUAL" | "BUSINESS",
      legal_business_name: String(form.get("legal_business_name") ?? "").trim(),
      tax_id: String(form.get("tax_id") ?? "").trim(),
      dlt_entity_id: String(form.get("dlt_entity_id") ?? "").trim() || null,
      acceptable_use_accepted: form.get("acceptable_use_accepted") === "on",
    });
  } catch (err) {
    errMsg = failure(
      err,
      "We could not send your verification details. Try again.",
    );
  }
  if (errMsg)
    redirect(`/portal/numbers?tab=buy&error=${encodeURIComponent(errMsg)}`);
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
  const tab: TabId = TABS.some((t) => t.id === rawTab)
    ? (rawTab as TabId)
    : "active";

  const [overviewRes, agentsRes, meRes, fwdDiagRes] = await Promise.all([
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listAgents()),
    tryLoad(() => getMe()),
    tab === "forward" || tab === "active"
      ? tryLoad(() => getForwardingDiagnostics())
      : Promise.resolve({ data: null, error: null }),
  ]);

  const overview = overviewRes.data;
  const agents = agentsRes.data ?? [];
  const nameOf = new Map(agents.map((a) => [a.agent_id, a.persona_name]));
  const me = meRes.data;
  const fwdDiag = fwdDiagRes.data;
  const assigned = overview?.assigned_numbers ?? [];
  const pool = overview?.available_pool ?? [];
  const forwarding = overview?.forwarding;
  const byocTrunks = overview?.byoc_trunks ?? [];
  const did = forwarding?.shared_ingress_did ?? "+914047362900";
  const carrierCode =
    fwdDiag?.carrier_operator ?? forwarding?.carrier_operator ?? null;
  const forwardingOn = Boolean(carrierCode);
  const forwardingVerified = Boolean(
    fwdDiag?.forwarding_verified ?? forwarding?.forwarding_verified,
  );
  const ownerMobile =
    fwdDiag?.owner_mobile_e164 ?? forwarding?.owner_mobile_e164 ?? null;
  const forwardingAgentId =
    fwdDiag?.forwarding_agent_id ?? forwarding?.forwarding_agent_id ?? null;
  const forwardingAgent =
    fwdDiag?.forwarding_agent_name ??
    (forwardingAgentId ? nameOf.get(forwardingAgentId) : null) ??
    "Your default employee";
  const verified = me?.kyc_status === "VERIFIED";
  const verification = verified
    ? { text: "Business verified", tone: "ok" as const }
    : me?.kyc_submitted
      ? { text: "Verification in review", tone: "warn" as const }
      : { text: "Not verified yet", tone: "warn" as const };
  const activeTrunks = byocTrunks.filter((t) => t.is_active);
  const lines = assigned.length + (forwardingOn ? 1 : 0) + activeTrunks.length;

  const employeeOptions = (
    <>
      <option value="">Your default employee</option>
      {agents.map((a) => (
        <option key={a.agent_id} value={a.agent_id}>
          {a.persona_name}, {a.name} ({languageName(a.primary_language)})
        </option>
      ))}
    </>
  );

  const savedText: Record<string, string> = {
    claimed: "Number claimed. Calls to it now reach the employee you chose.",
    bound: "Saved. That employee answers this number from the next call.",
    released:
      "Number released. It no longer rings your employees. Past conversations stay.",
    forwarding:
      "Forwarding saved. Dial the code on your mobile, then ring it from another phone to confirm.",
    byoc: "SIP line connected.",
    kyc: "Verification details sent. Our team checks them and confirms by email.",
  };

  const plainDid = did.replace(/\s+/g, "");
  const did10 = plainDid.startsWith("+91") ? plainDid.slice(3) : plainDid;
  const carrier = (carrierCode ?? "JIO").toUpperCase();
  const isJio = carrier === "JIO";
  const dialCodes = [
    { label: "When busy", code: isJio ? `*405*${did10}` : `**67*${plainDid}#` },
    {
      label: "When not answered",
      code: isJio ? `*403*${did10}` : `**61*${plainDid}#`,
    },
    { label: "Always", code: isJio ? `*401*${did10}` : `**21*${plainDid}#` },
    { label: "Turn off", code: isJio ? "*413" : "##002#" },
  ];

  return (
    <>
      <PageHeader
        title="Phone numbers"
        subtitle="How callers reach your employees: a new Indian number, the mobile your customers already call, or your own SIP line."
      >
        <Link
          className="chip-link"
          data-tone={verified ? undefined : "warn"}
          href="/portal/numbers?tab=buy#verify"
        >
          {verified ? (
            <SealCheck size={14} weight="fill" aria-hidden />
          ) : (
            <IdentificationCard size={14} aria-hidden />
          )}
          {verification.text}
        </Link>
      </PageHeader>

      {error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}
      {saved && savedText[saved] ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>{savedText[saved]}</span>
        </p>
      ) : null}

      {overviewRes.error ? <ErrorNotice error={overviewRes.error} /> : null}

      <nav className="tabs" aria-label="Ways to connect a phone line">
        {TABS.map((t) => (
          <Link
            key={t.id}
            href={`/portal/numbers?tab=${t.id}`}
            className="tab-link"
            aria-current={tab === t.id ? "page" : undefined}
          >
            {t.id === "active" ? (
              <Phone size={15} aria-hidden />
            ) : t.id === "buy" ? (
              <SimCard size={15} aria-hidden />
            ) : t.id === "forward" ? (
              <DeviceMobile size={15} aria-hidden />
            ) : (
              <HardDrives size={15} aria-hidden />
            )}
            {t.label}
            {t.id === "active" && overview ? (
              <span className="nav-count">{lines}</span>
            ) : null}
          </Link>
        ))}
      </nav>

      {tab === "active" && overview ? (
        lines === 0 ? (
          <EmptyState
            icon={<Phone size={20} />}
            title="No phone line yet"
            detail="Browser test calls work without one. To take real calls, get a new number or forward the mobile your customers already call."
            action={
              <>
                <Link
                  className="btn btn-primary btn-sm"
                  href="/portal/numbers?tab=buy"
                >
                  <SimCard size={14} aria-hidden /> Get a number
                </Link>
                <Link className="btn btn-sm" href="/portal/numbers?tab=forward">
                  <DeviceMobile size={14} aria-hidden /> Forward your mobile
                </Link>
              </>
            }
          />
        ) : (
          <Panel
            title="Who answers each line"
            sub="Change the employee any time. It applies from the next call."
            flush
          >
            <div className="list">
              {forwardingOn ? (
                <div
                  className="list-row"
                  style={{ flexWrap: "wrap", rowGap: 10 }}
                >
                  <span
                    className="glyph"
                    data-tone={forwardingVerified ? "ok" : "warn"}
                    aria-hidden
                  >
                    <DeviceMobile size={16} />
                  </span>
                  <span className="list-row-main" style={{ minWidth: 220 }}>
                    <span className="list-row-title tabular">
                      {mobileText(ownerMobile)}
                    </span>
                    <span className="list-row-sub">
                      Your mobile, forwarded on {CARRIERS[carrier] ?? carrier} ·
                      answered by {forwardingAgent}
                      {fwdDiag
                        ? ` · ${fwdDiag.diverted_calls_total} forwarded calls so far`
                        : ""}
                    </span>
                  </span>
                  <span className="list-row-meta">
                    <span
                      className="badge"
                      data-tone={forwardingVerified ? "ok" : "warn"}
                    >
                      {forwardingVerified
                        ? "Working"
                        : "Waiting for a first call"}
                    </span>
                    <Link
                      className="btn btn-ghost btn-sm"
                      href="/portal/numbers?tab=forward"
                    >
                      Settings <ArrowRight size={12} aria-hidden />
                    </Link>
                  </span>
                </div>
              ) : null}

              {assigned.map((num) => {
                const facts = [
                  numberTypeLabel(num.number_type),
                  num.telecom_circle,
                  num.monthly_rental_cost_paise
                    ? `${formatRupeesFromPaise(num.monthly_rental_cost_paise)} a month`
                    : null,
                ].filter(Boolean);
                return (
                  <div
                    key={num.number_id}
                    className="list-row"
                    style={{ flexWrap: "wrap", rowGap: 10 }}
                  >
                    <span className="glyph" data-tone="ok" aria-hidden>
                      <PhoneIncoming size={16} />
                    </span>
                    <span className="list-row-main" style={{ minWidth: 200 }}>
                      <span className="list-row-title tabular">
                        {formatPhone(num.e164_number)}
                      </span>
                      <span className="list-row-sub">{facts.join(" · ")}</span>
                    </span>
                    <StatusPill status={num.status} />
                    <form
                      action={bindAgentAction}
                      className="cluster"
                      style={{ gap: 6, flexWrap: "nowrap", flexShrink: 0 }}
                    >
                      <input
                        type="hidden"
                        name="number_id"
                        value={num.number_id}
                      />
                      <select
                        className="select"
                        name="agent_id"
                        aria-label={`Employee who answers ${formatPhone(num.e164_number)}`}
                        defaultValue={num.assigned_agent_id ?? ""}
                        style={{ minWidth: 220 }}
                      >
                        {employeeOptions}
                      </select>
                      <button className="btn btn-sm" type="submit">
                        Save
                      </button>
                    </form>
                    <details
                      className="disclosure"
                      style={{ flexBasis: "100%" }}
                    >
                      <summary>Release this number</summary>
                      <div
                        className="disclosure-body spread"
                        style={{ flexWrap: "wrap", gap: 12 }}
                      >
                        <span
                          className="muted"
                          style={{ fontSize: 13, maxWidth: "60ch" }}
                        >
                          Calls to {formatPhone(num.e164_number)} stop reaching
                          your employees and the number goes back to the pool.
                          Past conversations stay.
                        </span>
                        <form action={releaseNumberAction}>
                          <input
                            type="hidden"
                            name="number_id"
                            value={num.number_id}
                          />
                          <button
                            className="btn btn-danger btn-sm"
                            type="submit"
                          >
                            Release number
                          </button>
                        </form>
                      </div>
                    </details>
                  </div>
                );
              })}

              {activeTrunks.map((t) => (
                <div key={t.trunk_id} className="list-row">
                  <span className="glyph" aria-hidden>
                    <HardDrives size={16} />
                  </span>
                  <span className="list-row-main">
                    <span className="list-row-title">{t.name}</span>
                    <span className="list-row-sub">
                      Your SIP line ·{" "}
                      {PROVIDERS[t.provider] ?? humanizeStatus(t.provider)} ·{" "}
                      {DIRECTIONS[t.direction] ?? humanizeStatus(t.direction)}
                    </span>
                  </span>
                  <StatusPill status={t.health_status} />
                </div>
              ))}
            </div>
          </Panel>
        )
      ) : null}

      {tab === "buy" ? (
        <div className="stack">
          <Panel
            title="Choose a number"
            icon={<SimCard size={16} aria-hidden />}
            sub="Pick a local number and the employee who answers it. You can change the employee later."
            flush
          >
            {!overview ? (
              <p
                className="muted"
                style={{ margin: 0, padding: "14px 18px", fontSize: 13.5 }}
              >
                Numbers could not be loaded. Refresh the page to try again.
              </p>
            ) : pool.length === 0 ? (
              <p
                className="muted"
                style={{ margin: 0, padding: "14px 18px", fontSize: 13.5 }}
              >
                No numbers are free right now. Forward your existing mobile
                instead, or check back later.{" "}
                <Link
                  href="/portal/numbers?tab=forward"
                  style={{ fontWeight: 600, color: "var(--text)" }}
                >
                  Forward your mobile <ArrowRight size={12} aria-hidden />
                </Link>
              </p>
            ) : (
              <div className="list">
                {pool.map((item) => (
                  <div
                    key={item.number_id}
                    className="list-row"
                    style={{ flexWrap: "wrap", rowGap: 10 }}
                  >
                    <span className="glyph" aria-hidden>
                      <Phone size={16} />
                    </span>
                    <span className="list-row-main" style={{ minWidth: 200 }}>
                      <span className="list-row-title tabular">
                        {formatPhone(item.e164_number)}
                      </span>
                      <span className="list-row-sub">
                        {[
                          numberTypeLabel(item.number_type),
                          item.telecom_circle,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </span>
                    <form
                      action={claimNumberAction}
                      className="cluster"
                      style={{ gap: 6, flexWrap: "nowrap", flexShrink: 0 }}
                    >
                      <input
                        type="hidden"
                        name="number_id"
                        value={item.number_id}
                      />
                      <select
                        className="select"
                        name="agent_id"
                        aria-label={`Employee who answers ${formatPhone(item.e164_number)}`}
                        defaultValue={agents[0]?.agent_id ?? ""}
                        style={{ minWidth: 220 }}
                      >
                        {employeeOptions}
                      </select>
                      <button className="btn btn-primary btn-sm" type="submit">
                        Claim
                      </button>
                    </form>
                  </div>
                ))}
              </div>
            )}
          </Panel>

          <Panel
            id="verify"
            title="Verify your business"
            icon={<IdentificationCard size={16} aria-hidden />}
            sub="Indian telecom rules expect a business to be verified before it calls people. It takes a minute."
            actions={
              <span className="badge" data-tone={verification.tone}>
                {verification.text}
              </span>
            }
          >
            {verified ? (
              <p className="notice" data-tone="ok" style={{ margin: 0 }}>
                <SealCheck size={18} weight="fill" aria-hidden />
                <span>
                  Your business is verified. Outgoing calls to your leads are
                  switched on.
                </span>
              </p>
            ) : (
              <form action={submitKycAction} className="stack">
                {me?.kyc_submitted ? (
                  <p className="notice" data-tone="warn" style={{ margin: 0 }}>
                    <span>
                      We have your details and are checking them. You can
                      correct them below if needed.
                    </span>
                  </p>
                ) : null}
                <div className="form-grid">
                  <label className="field">
                    <span>Type</span>
                    <select
                      className="select"
                      name="entity_type"
                      defaultValue="BUSINESS"
                    >
                      <option value="BUSINESS">
                        Business, clinic or institute
                      </option>
                      <option value="INDIVIDUAL">
                        Individual or sole owner
                      </option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Registered name</span>
                    <input
                      className="input"
                      name="legal_business_name"
                      defaultValue={me?.legal_business_name ?? ""}
                      placeholder="Smile Dental Care Pvt Ltd"
                      required
                    />
                  </label>
                  <label className="field">
                    <span>PAN or GSTIN</span>
                    <input
                      className="input"
                      name="tax_id"
                      placeholder="ABCDE1234F"
                      autoComplete="off"
                      required
                    />
                  </label>
                  <label className="field">
                    <span>TRAI DLT entity ID (optional)</span>
                    <input
                      className="input"
                      name="dlt_entity_id"
                      defaultValue={me?.dlt_entity_id ?? ""}
                      placeholder="1101XXXXXXXXXXXX"
                    />
                  </label>
                </div>
                <label className="check">
                  <input
                    type="checkbox"
                    name="acceptable_use_accepted"
                    required
                  />
                  <span>
                    My employees will only call people who enquired, agreed to
                    be called, or bought from my business. No bought or scraped
                    lists.
                  </span>
                </label>
                <div>
                  <button className="btn btn-primary" type="submit">
                    Send for verification
                  </button>
                </div>
              </form>
            )}
          </Panel>
        </div>
      ) : null}

      {tab === "forward" ? (
        <div className="grid-main-aside">
          <Panel
            title="Forward the mobile your customers already call"
            icon={<DeviceMobile size={16} aria-hidden />}
            sub="Keep your number. When you are busy or do not pick up, your carrier sends the call to your employee."
          >
            <div className="stack">
              <div className="stack-sm">
                <strong style={{ fontSize: 14 }}>
                  1. Copy your Arohha number
                </strong>
                <CopyDidBox didNumber={did} />
              </div>

              <div className="stack-sm">
                <strong style={{ fontSize: 14 }}>
                  2. Dial a code from your mobile (
                  {CARRIERS[carrier] ?? carrier})
                </strong>
                <p className="muted" style={{ margin: 0, fontSize: 13 }}>
                  Most businesses set both &ldquo;when busy&rdquo; and
                  &ldquo;when not answered&rdquo;, so you still pick up when you
                  can. Your phone&apos;s call settings or your carrier&apos;s
                  app work too.
                </p>
                <dl className="kv">
                  {dialCodes.map((c) => (
                    <div key={c.label} style={{ display: "contents" }}>
                      <dt>{c.label}</dt>
                      <dd>
                        <a
                          className="mono"
                          href={`tel:${encodeURIComponent(c.code)}`}
                        >
                          {c.code}
                        </a>
                      </dd>
                    </div>
                  ))}
                </dl>
              </div>

              <form action={saveForwardingAction} className="stack-sm">
                <strong style={{ fontSize: 14 }}>
                  3. Tell us your carrier and who answers
                </strong>
                <div className="form-grid">
                  <label className="field">
                    <span>Carrier</span>
                    <select
                      className="select"
                      name="carrier_operator"
                      defaultValue={forwarding?.carrier_operator ?? "JIO"}
                    >
                      <option value="JIO">Jio</option>
                      <option value="AIRTEL">Airtel</option>
                      <option value="VI">Vi (Vodafone Idea)</option>
                      <option value="BSNL">BSNL</option>
                    </select>
                  </label>
                  <label className="field">
                    <span>How you set it up</span>
                    <select
                      className="select"
                      name="forwarding_setup_method"
                      defaultValue={
                        forwarding?.forwarding_setup_method ??
                        "NATIVE_OS_SETTINGS"
                      }
                    >
                      <option value="NATIVE_OS_SETTINGS">
                        Phone call settings or dial code
                      </option>
                      <option value="CARRIER_APP">
                        MyJio, Airtel Thanks or Vi app
                      </option>
                    </select>
                  </label>
                  <label className="field">
                    <span>Employee who answers</span>
                    <select
                      className="select"
                      name="agent_id"
                      defaultValue={forwarding?.forwarding_agent_id ?? ""}
                    >
                      {employeeOptions}
                    </select>
                  </label>
                </div>
                <div>
                  <button className="btn btn-primary" type="submit">
                    Save forwarding
                  </button>
                </div>
              </form>
            </div>
          </Panel>

          <div className="stack">
            <Panel
              title="Is it working?"
              actions={
                <span
                  className="badge"
                  data-tone={
                    forwardingVerified
                      ? "ok"
                      : forwardingOn
                        ? "warn"
                        : undefined
                  }
                >
                  {forwardingVerified
                    ? "Working"
                    : forwardingOn
                      ? "Not confirmed yet"
                      : "Not set up"}
                </span>
              }
            >
              <dl className="kv">
                <dt>Your mobile</dt>
                <dd className="tabular">{mobileText(ownerMobile)}</dd>
                <dt>Answered by</dt>
                <dd>{forwardingAgent}</dd>
                <dt>Forwarded calls</dt>
                <dd className="tabular">
                  {fwdDiag?.diverted_calls_total ?? 0} handled,{" "}
                  {fwdDiag?.diverted_calls_resolved ?? 0} resolved
                </dd>
                <dt>Last one</dt>
                <dd>
                  {fwdDiag?.last_diverted_call_at
                    ? formatRelativeIST(fwdDiag.last_diverted_call_at)
                    : "None yet"}
                </dd>
              </dl>
            </Panel>
            <Panel title="Check it in a minute">
              <ol
                style={{
                  margin: 0,
                  paddingLeft: 18,
                  display: "grid",
                  gap: 8,
                  fontSize: 13.5,
                }}
              >
                <li>
                  Dial the code from{" "}
                  {ownerMobile
                    ? formatPhone(ownerMobile)
                    : "your registered mobile"}
                  .
                </li>
                <li>
                  Ask someone to ring that mobile and let it go unanswered.
                </li>
                <li>
                  Your employee picks up, and this card switches to Working on
                  its own.
                </li>
              </ol>
            </Panel>
          </div>
        </div>
      ) : null}

      {tab === "byoc" ? (
        <div className="grid-main-aside">
          <Panel
            title="Connect your own SIP line"
            icon={<HardDrives size={16} aria-hidden />}
            sub="For businesses that already have a SIP trunk with Exotel, Plivo, Vobiz, Tata Tele or Airtel IQ."
          >
            <form action={registerByocAction} className="stack">
              <div className="form-grid">
                <label className="field">
                  <span>Number on that line</span>
                  <input
                    className="input tabular"
                    name="e164_number"
                    placeholder="+914041234567"
                    required
                  />
                </label>
                <label className="field">
                  <span>Provider</span>
                  <select
                    className="select"
                    name="provider"
                    defaultValue="EXOTEL_VSIP"
                  >
                    {Object.entries(PROVIDERS).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  <span>Telecom circle</span>
                  <input
                    className="input"
                    name="telecom_circle"
                    defaultValue="Telangana"
                    required
                  />
                </label>
                <label className="field">
                  <span>SIP host</span>
                  <input
                    className="input"
                    name="sip_address"
                    placeholder="sip.exotel.com"
                    required
                  />
                </label>
                <label className="field">
                  <span>SIP username (optional)</span>
                  <input
                    className="input"
                    name="auth_username"
                    placeholder="tenant_sip_user"
                    autoComplete="off"
                  />
                </label>
                <label className="field">
                  <span>Employee who answers</span>
                  <select
                    className="select"
                    name="agent_id"
                    defaultValue={agents[0]?.agent_id ?? ""}
                  >
                    {employeeOptions}
                  </select>
                </label>
              </div>
              <div>
                <button className="btn btn-primary" type="submit">
                  Connect SIP line
                </button>
              </div>
            </form>
          </Panel>
          <Panel title="Connected lines" flush>
            {byocTrunks.length === 0 ? (
              <p
                className="muted"
                style={{ margin: 0, padding: "14px 18px", fontSize: 13.5 }}
              >
                None yet. Lines you connect show here with their health.
              </p>
            ) : (
              <div className="list">
                {byocTrunks.map((t) => (
                  <div key={t.trunk_id} className="list-row">
                    <span className="list-row-main">
                      <span className="list-row-title">{t.name}</span>
                      <span className="list-row-sub">
                        {PROVIDERS[t.provider] ?? humanizeStatus(t.provider)} ·{" "}
                        {t.sip_address} ·{" "}
                        {DIRECTIONS[t.direction] ?? humanizeStatus(t.direction)}
                        {t.is_active ? "" : " · switched off"}
                      </span>
                    </span>
                    <StatusPill status={t.health_status} />
                  </div>
                ))}
              </div>
            )}
          </Panel>
        </div>
      ) : null}
    </>
  );
}
