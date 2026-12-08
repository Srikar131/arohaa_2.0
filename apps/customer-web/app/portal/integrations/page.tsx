import {
  CheckCircle,
  IdentificationBadge,
  Key,
  PlugsConnected,
  UsersThree,
  WarningCircle,
  WebhooksLogo,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { ApiKeyCreator, type ApiKeyState } from "@/components/api-key-creator";
import { CopyButton } from "@/components/copy-button";
import { LeadSourceKit, TestLead } from "@/components/instant-trigger-kit";
import {
  EmptyState,
  ErrorNotice,
  PageHeader,
  Panel,
  StatusPill,
  tryLoad,
} from "@/components/portal-ui";
import { SecretField } from "@/components/secret-field";
import {
  connectIntegration,
  createApiKey,
  createWebhook,
  deleteWebhook,
  getMe,
  listAgents,
  listApiKeys,
  listIntegrations,
  listWebhooks,
  revokeApiKey,
} from "@/lib/customer-api";
import { humanizeStatus, languageName, relativeLower } from "@/lib/format";
import { gatewayBaseUrl } from "@/lib/gateway";

export const dynamic = "force-dynamic";

const CRM_CATALOG = [
  { key: "GENERIC_WEBHOOK", label: "Any app (Zapier, Pabbly, Make)" },
  { key: "GOOGLE_SHEETS", label: "Google Sheets" },
  { key: "WEBSITE_WIDGET", label: "Website form" },
  { key: "META_LEAD_ADS", label: "Meta lead ads" },
  { key: "INDIAMART", label: "IndiaMART" },
  { key: "ZOHO_CRM", label: "Zoho CRM" },
  { key: "LEADSQUARED", label: "LeadSquared" },
  { key: "SHOPIFY", label: "Shopify orders" },
  { key: "WOOCOMMERCE", label: "WooCommerce orders" },
  { key: "FRESHDESK", label: "Freshdesk tickets" },
  { key: "PRACTO", label: "Practo appointments" },
  { key: "HEALTHPLIX", label: "HealthPlix" },
] as const;

const PROVIDER_LABEL: Record<string, string> = Object.fromEntries(
  CRM_CATALOG.map((c) => [c.key, c.label]),
);

const WEBHOOK_EVENTS = [
  "CALL_COMPLETED",
  "LEAD_QUALIFIED",
  "OWNER_REPLIED_ESCALATION",
];

const EVENT_LABEL: Record<string, string> = {
  CALL_COMPLETED: "Call finished",
  LEAD_QUALIFIED: "Lead qualified",
  OWNER_REPLIED_ESCALATION: "You answered a Needs you question",
};

function failure(err: unknown, fallback: string) {
  return err instanceof Error && err.message ? err.message : fallback;
}

async function createKeyAction(
  _prev: ApiKeyState,
  form: FormData,
): Promise<ApiKeyState> {
  "use server";
  const name = String(form.get("name") ?? "").trim();
  if (!name) return { error: "Give the key a name, such as Website form." };
  try {
    const created = await createApiKey({
      name,
      // The gateway grants a portal key nothing but leads:write, since keys end up in public places.
      scopes: ["leads:write"],
    });
    revalidatePath("/portal/integrations");
    return { key: created.key, name: created.name };
  } catch (err) {
    return { error: failure(err, "We could not create a key. Try again.") };
  }
}

async function revokeKeyAction(form: FormData) {
  "use server";
  const keyId = String(form.get("key_id") ?? "");
  let errMsg: string | null = keyId ? null : "Choose a key to revoke.";
  if (keyId) {
    try {
      await revokeApiKey(keyId);
    } catch (err) {
      errMsg = failure(err, "We could not revoke that key. Try again.");
    }
  }
  if (errMsg)
    redirect(`/portal/integrations?error=${encodeURIComponent(errMsg)}`);
  revalidatePath("/portal/integrations");
  redirect("/portal/integrations?saved=revoked");
}

async function connectCrmAction(form: FormData) {
  "use server";
  const provider = String(form.get("provider") ?? "").trim();
  const secret = String(form.get("webhook_secret") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  const lang = String(form.get("default_language") ?? "en-IN");
  let errMsg: string | null = provider ? null : "Choose the app to connect.";
  if (provider) {
    try {
      await connectIntegration({
        provider,
        webhook_secret: secret || undefined,
        config: { agent_id: agentId || undefined, default_language: lang },
      });
    } catch (err) {
      errMsg = failure(err, "We could not connect that app. Try again.");
    }
  }
  if (errMsg)
    redirect(`/portal/integrations?error=${encodeURIComponent(errMsg)}#apps`);
  revalidatePath("/portal/integrations");
  redirect("/portal/integrations?saved=connected#apps");
}

async function addWebhookAction(form: FormData) {
  "use server";
  const url = String(form.get("url") ?? "").trim();
  const secret = String(form.get("secret") ?? "").trim();
  let errMsg: string | null = null;
  if (!/^https:\/\//i.test(url))
    errMsg = "Use an address that starts with https://";
  else if (secret.length < 16)
    errMsg =
      "The signing secret needs at least 16 characters. Use Generate for a strong one.";
  if (!errMsg) {
    try {
      await createWebhook({ url, events: WEBHOOK_EVENTS, secret });
    } catch (err) {
      errMsg = failure(
        err,
        "We could not add that address. Check it and try again.",
      );
    }
  }
  if (errMsg)
    redirect(
      `/portal/integrations?error=${encodeURIComponent(errMsg)}#webhooks`,
    );
  revalidatePath("/portal/integrations");
  redirect("/portal/integrations?saved=webhook#webhooks");
}

async function disableWebhookAction(form: FormData) {
  "use server";
  const id = String(form.get("endpoint_id") ?? "");
  let errMsg: string | null = id ? null : "Choose an address to stop.";
  if (id) {
    try {
      await deleteWebhook(id);
    } catch (err) {
      errMsg = failure(err, "We could not stop that address. Try again.");
    }
  }
  if (errMsg)
    redirect(
      `/portal/integrations?error=${encodeURIComponent(errMsg)}#webhooks`,
    );
  revalidatePath("/portal/integrations");
  redirect("/portal/integrations?saved=stopped#webhooks");
}

export default async function IntegrationsPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; saved?: string }>;
}) {
  const { error, saved } = await searchParams;
  const [intRes, whRes, keyRes, agentsRes, meRes] = await Promise.all([
    tryLoad(() => listIntegrations()),
    tryLoad(() => listWebhooks()),
    tryLoad(() => listApiKeys()),
    tryLoad(() => listAgents()),
    tryLoad(() => getMe()),
  ]);
  const publicGatewayUrl = (
    process.env.NEXT_PUBLIC_API_GATEWAY_URL?.trim() || gatewayBaseUrl()
  ).replace(/\/+$/, "");
  const agents = agentsRes.data ?? [];
  const nameOf = new Map(agents.map((a) => [a.agent_id, a.persona_name]));
  const integrations = intRes.data ?? [];
  const webhooks = whRes.data ?? [];
  const keys = keyRes.data ?? [];
  const activeKeys = keys.filter((k) => !k.revoked_at);
  const tenantId = meRes.data?.tenant_id ?? "";
  const leadUrl = (provider: string) =>
    `${publicGatewayUrl}/v1/crm/${provider}/webhook?tenant_id=${tenantId || "YOUR_ACCOUNT_ID"}`;

  const journey: Array<{
    title: string;
    text: string;
    done: boolean | null;
    href: string;
  }> = [
    {
      title: "Create an API key",
      text: "Your lead sources use it to prove they are yours.",
      done: activeKeys.length > 0,
      href: "#keys",
    },
    {
      title: "Connect a lead source",
      text: "A sheet, a website form, an ad or your CRM.",
      done:
        activeKeys.some((k) => k.last_used_at) ||
        integrations.some((i) => i.status === "CONNECTED"),
      href: "#sources",
    },
    {
      title: "Send a test lead",
      text: "See how Arohha reads it, or get a call yourself.",
      done: null,
      href: "#test",
    },
    {
      title: "Send results back",
      text: "Optional. Post call outcomes to your own system.",
      done: webhooks.some((w) => w.is_active),
      href: "#webhooks",
    },
  ];
  const currentStep = journey.findIndex((s) => s.done === false);

  const savedText: Record<string, string> = {
    revoked: "Key revoked. Anything still using it is refused from now on.",
    connected: "App connected. Leads it sends now reach your employee.",
    webhook:
      "Address added. Arohha posts call results to it from the next call.",
    stopped: "Address stopped. Arohha no longer sends results to it.",
  };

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

  return (
    <>
      <PageHeader
        title="Instant leads and API"
        subtitle="New enquiries from your forms, sheets and ads go straight to an employee, who calls them back within about 30 seconds during calling hours."
      >
        <Link className="btn" href="/portal/leads">
          <UsersThree size={16} aria-hidden /> Leads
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

      <div className="stack">
        <section className="panel" aria-label="Setup steps">
          <ol
            className="steps"
            style={{ margin: 0, padding: 0, listStyle: "none" }}
          >
            {journey.map((step, i) => (
              <li
                key={step.title}
                className="step"
                data-state={
                  step.done ? "done" : i === currentStep ? "current" : undefined
                }
              >
                <span className="step-index">
                  {step.done ? (
                    <CheckCircle size={13} weight="bold" aria-hidden />
                  ) : (
                    i + 1
                  )}
                </span>
                <a className="step-title" href={step.href}>
                  {step.title}
                  {step.done ? (
                    <span className="visually-hidden"> (done)</span>
                  ) : null}
                </a>
                <span className="step-text">{step.text}</span>
              </li>
            ))}
          </ol>
        </section>

        <div className="grid-main-aside">
          <div className="stack">
            <div id="sources">
              <LeadSourceKit
                tenantId={tenantId}
                gatewayUrl={publicGatewayUrl}
              />
            </div>

            <TestLead
              agents={agents}
              ownerMobile={meRes.data?.owner_mobile_e164 ?? ""}
            />

            <Panel
              id="apps"
              title="Connected apps"
              icon={<PlugsConnected size={16} aria-hidden />}
              sub="Connect a CRM, store or booking tool so its leads, orders and tickets reach an employee."
              flush
            >
              {intRes.error ? (
                <div className="panel-body">
                  <ErrorNotice error={intRes.error} />
                </div>
              ) : integrations.length > 0 ? (
                <div className="list">
                  {integrations.map((i) => {
                    const agentId =
                      typeof i.config?.agent_id === "string"
                        ? i.config.agent_id
                        : null;
                    const lang =
                      typeof i.config?.default_language === "string"
                        ? i.config.default_language
                        : "en-IN";
                    return (
                      <div key={i.integration_id} className="list-row">
                        <span
                          className="glyph"
                          data-tone={
                            i.status === "CONNECTED" ? "ok" : undefined
                          }
                          aria-hidden
                        >
                          <PlugsConnected size={16} />
                        </span>
                        <span className="list-row-main">
                          <span className="list-row-title">
                            {PROVIDER_LABEL[i.provider] ??
                              humanizeStatus(i.provider)}
                          </span>
                          <span className="list-row-sub">
                            {agentId
                              ? (nameOf.get(agentId) ?? "An employee")
                              : "Your default employee"}{" "}
                            · {languageName(lang)} · updated{" "}
                            {relativeLower(i.updated_at)}
                          </span>
                        </span>
                        <StatusPill status={i.status} />
                        <CopyButton
                          text={leadUrl(i.provider)}
                          label="Copy address"
                          ariaLabel={`Copy the lead address for ${i.provider}`}
                        />
                      </div>
                    );
                  })}
                </div>
              ) : null}
              <div
                className="panel-body"
                style={
                  integrations.length > 0
                    ? { borderTop: "1px solid var(--border)" }
                    : undefined
                }
              >
                <form action={connectCrmAction} className="stack">
                  <div className="form-grid">
                    <label className="field">
                      <span>App</span>
                      <select
                        className="select"
                        name="provider"
                        defaultValue="ZOHO_CRM"
                      >
                        {CRM_CATALOG.map((c) => (
                          <option key={c.key} value={c.key}>
                            {c.label}
                          </option>
                        ))}
                      </select>
                    </label>
                    <label className="field">
                      <span>Employee who calls</span>
                      <select
                        className="select"
                        name="agent_id"
                        defaultValue=""
                      >
                        {employeeOptions}
                      </select>
                    </label>
                    <label className="field">
                      <span>Language to start in</span>
                      <select
                        className="select"
                        name="default_language"
                        defaultValue="en-IN"
                      >
                        <option value="en-IN">English</option>
                        <option value="te-IN">Telugu</option>
                        <option value="hi-IN">Hindi</option>
                      </select>
                    </label>
                  </div>
                  <SecretField
                    name="webhook_secret"
                    label="Signing secret (optional)"
                    hint="Shopify, WooCommerce, Zoho, LeadSquared and Freshdesk can sign each request with it. For other apps, leave it empty and use an API key."
                  />
                  <div>
                    <button className="btn btn-primary" type="submit">
                      Connect app
                    </button>
                  </div>
                </form>
              </div>
            </Panel>

            <Panel
              id="webhooks"
              title="Send results to your system"
              icon={<WebhooksLogo size={16} aria-hidden />}
              sub="After each call Arohha posts what happened to your address: finished calls, qualified leads and your Needs you answers."
              flush
            >
              {whRes.error ? (
                <div className="panel-body">
                  <ErrorNotice error={whRes.error} />
                </div>
              ) : webhooks.length > 0 ? (
                <div className="list">
                  {webhooks.map((w) => (
                    <div
                      key={w.webhook_endpoint_id}
                      className="list-row"
                      style={{ flexWrap: "wrap", rowGap: 8 }}
                    >
                      <span className="list-row-main" style={{ minWidth: 240 }}>
                        <span
                          className="list-row-title mono"
                          style={{ fontSize: 12.5 }}
                        >
                          {w.url}
                        </span>
                        <span className="list-row-sub">
                          {w.events
                            .map((e) => EVENT_LABEL[e] ?? humanizeStatus(e))
                            .join(", ")}{" "}
                          · added {relativeLower(w.created_at)}
                        </span>
                      </span>
                      <span
                        className="badge"
                        data-tone={w.is_active ? "ok" : undefined}
                      >
                        {w.is_active ? "Sending" : "Stopped"}
                      </span>
                      {w.is_active ? (
                        <details
                          className="disclosure"
                          style={{ flexBasis: "100%" }}
                        >
                          <summary>Stop sending to this address</summary>
                          <div
                            className="disclosure-body spread"
                            style={{ flexWrap: "wrap", gap: 10 }}
                          >
                            <span className="muted" style={{ fontSize: 13 }}>
                              Results stop at once. To start again, add the
                              address as new.
                            </span>
                            <form action={disableWebhookAction}>
                              <input
                                type="hidden"
                                name="endpoint_id"
                                value={w.webhook_endpoint_id}
                              />
                              <button
                                className="btn btn-danger btn-sm"
                                type="submit"
                              >
                                Stop sending
                              </button>
                            </form>
                          </div>
                        </details>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : null}
              <div
                className="panel-body stack"
                style={
                  webhooks.length > 0
                    ? { borderTop: "1px solid var(--border)" }
                    : undefined
                }
              >
                <form action={addWebhookAction} className="stack">
                  <label className="field">
                    <span>Your address</span>
                    <input
                      className="input"
                      name="url"
                      type="url"
                      pattern="https://.*"
                      placeholder="https://crm.yourbusiness.in/arohha"
                      required
                    />
                  </label>
                  <SecretField
                    name="secret"
                    label="Signing secret"
                    required
                    minLength={16}
                    hint="At least 16 characters. Keep a copy: your system uses it to check each request really came from Arohha."
                  />
                  <div>
                    <button className="btn btn-primary" type="submit">
                      Add address
                    </button>
                  </div>
                </form>
                <details className="disclosure">
                  <summary>How to check a request is from Arohha</summary>
                  <div
                    className="disclosure-body stack-sm"
                    style={{ fontSize: 13 }}
                  >
                    <span>
                      Each request carries <code>X-Arohha-Event</code>,{" "}
                      <code>X-Arohha-Event-Id</code>,{" "}
                      <code>X-Arohha-Timestamp</code> and{" "}
                      <code>X-Arohha-Signature</code>.
                    </span>
                    <span>
                      The signature is <code>v1=</code> followed by the HMAC
                      SHA-256 hex digest of the timestamp, a dot, and the raw
                      body, made with your signing secret. Reject requests whose
                      signature does not match.
                    </span>
                  </div>
                </details>
              </div>
            </Panel>
          </div>

          <div className="stack">
            <Panel
              id="keys"
              title="API keys"
              icon={<Key size={16} aria-hidden />}
              sub="Send a key as Authorization: Bearer followed by the key. A key can only send leads."
              flush
            >
              <div className="panel-body">
                <ApiKeyCreator action={createKeyAction} />
              </div>
              {keyRes.error ? (
                <div className="panel-body">
                  <ErrorNotice error={keyRes.error} />
                </div>
              ) : keys.length === 0 ? null : (
                <div
                  className="list"
                  style={{ borderTop: "1px solid var(--border)" }}
                >
                  {keys.map((k) => (
                    <div
                      key={k.key_id}
                      className="list-row"
                      style={{ flexWrap: "wrap", rowGap: 8 }}
                    >
                      <span className="list-row-main">
                        <span className="list-row-title">{k.name}</span>
                        <span className="list-row-sub">
                          <span className="mono">{k.key_prefix}...</span> ·{" "}
                          {k.revoked_at
                            ? `revoked ${relativeLower(k.revoked_at)}`
                            : k.last_used_at
                              ? `last used ${relativeLower(k.last_used_at)}`
                              : "never used"}
                        </span>
                      </span>
                      <span
                        className="badge"
                        data-tone={k.revoked_at ? undefined : "ok"}
                      >
                        {k.revoked_at ? "Revoked" : "Active"}
                      </span>
                      {k.revoked_at ? null : (
                        <details
                          className="disclosure"
                          style={{ flexBasis: "100%" }}
                        >
                          <summary>Revoke</summary>
                          <div className="disclosure-body stack-sm">
                            <span className="muted" style={{ fontSize: 12.5 }}>
                              Sheets, forms and apps using this key stop sending
                              leads at once. This cannot be undone.
                            </span>
                            <form action={revokeKeyAction}>
                              <input
                                type="hidden"
                                name="key_id"
                                value={k.key_id}
                              />
                              <button
                                className="btn btn-danger btn-sm"
                                type="submit"
                              >
                                Revoke {k.name}
                              </button>
                            </form>
                          </div>
                        </details>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </Panel>

            <Panel
              title="Your account ID"
              icon={<IdentificationBadge size={16} aria-hidden />}
            >
              {tenantId ? (
                <div className="stack-sm">
                  <span className="muted" style={{ fontSize: 12.5 }}>
                    Some tools ask for it. It is already part of every address
                    on this page.
                  </span>
                  <div
                    className="inset spread"
                    style={{ gap: 8, padding: "8px 10px" }}
                  >
                    <span
                      className="mono"
                      style={{
                        fontSize: 12,
                        overflowWrap: "anywhere",
                        minWidth: 0,
                      }}
                    >
                      {tenantId}
                    </span>
                    <CopyButton text={tenantId} ariaLabel="Copy account ID" />
                  </div>
                </div>
              ) : (
                <EmptyState
                  title="Not available"
                  detail="Refresh the page to load your account ID."
                />
              )}
            </Panel>
          </div>
        </div>
      </div>
    </>
  );
}
