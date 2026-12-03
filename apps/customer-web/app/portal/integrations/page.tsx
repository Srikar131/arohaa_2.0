import { revalidatePath } from "next/cache";

import { InstantTriggerKit } from "@/components/instant-trigger-kit";
import { ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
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
import { formatDateTimeIST } from "@/lib/format";
import { gatewayBaseUrl } from "@/lib/gateway";

export const dynamic = "force-dynamic";

const CRM_CATALOG = [
  { key: "GENERIC_WEBHOOK", label: "Universal Webhook / Zapier / Pabbly / Make" },
  { key: "GOOGLE_SHEETS", label: "Google Sheets (Apps Script)" },
  { key: "WEBSITE_WIDGET", label: "Website Instant Callback Widget" },
  { key: "META_LEAD_ADS", label: "Meta / Facebook Lead Ads" },
  { key: "INDIAMART", label: "IndiaMART Lead Push" },
  { key: "ZOHO_CRM", label: "Zoho CRM" },
  { key: "LEADSQUARED", label: "LeadSquared" },
  { key: "SHOPIFY", label: "Shopify COD / Orders" },
  { key: "WOOCOMMERCE", label: "WooCommerce" },
  { key: "FRESHDESK", label: "Freshdesk Tickets" },
  { key: "PRACTO", label: "Practo Appointments" },
  { key: "HEALTHPLIX", label: "HealthPlix Clinics" },
] as const;

async function connectCrmAction(form: FormData) {
  "use server";
  const provider = String(form.get("provider") ?? "").trim();
  const secret = String(form.get("webhook_secret") ?? "").trim();
  const agentId = String(form.get("agent_id") ?? "").trim();
  const lang = String(form.get("default_language") ?? "en-IN");
  if (provider) {
    await connectIntegration({
      provider,
      webhook_secret: secret || undefined,
      config: { agent_id: agentId || undefined, default_language: lang },
    }).catch(() => undefined);
  }
  revalidatePath("/portal/integrations");
}

async function addWebhookAction(form: FormData) {
  "use server";
  const url = String(form.get("url") ?? "").trim();
  const secret = String(form.get("secret") ?? "").trim();
  if (url && secret) {
    await createWebhook({
      url,
      events: ["CALL_COMPLETED", "LEAD_QUALIFIED", "OWNER_REPLIED_ESCALATION"],
      secret,
    }).catch(() => undefined);
  }
  revalidatePath("/portal/integrations");
}

async function disableWebhookAction(form: FormData) {
  "use server";
  const id = String(form.get("endpoint_id") ?? "");
  if (id) {
    await deleteWebhook(id).catch(() => undefined);
  }
  revalidatePath("/portal/integrations");
}

async function createKeyAction(form: FormData) {
  "use server";
  const name = String(form.get("name") ?? "").trim();
  if (name) {
    await createApiKey({ name, scopes: ["leads:write", "calls:write"] }).catch(() => undefined);
  }
  revalidatePath("/portal/integrations");
}

async function revokeKeyAction(form: FormData) {
  "use server";
  const keyId = String(form.get("key_id") ?? "");
  if (keyId) {
    await revokeApiKey(keyId).catch(() => undefined);
  }
  revalidatePath("/portal/integrations");
}

export default async function IntegrationsPage() {
  const [intRes, whRes, keyRes, agentsRes, meRes] = await Promise.all([
    tryLoad(() => listIntegrations()),
    tryLoad(() => listWebhooks()),
    tryLoad(() => listApiKeys()),
    tryLoad(() => listAgents()),
    tryLoad(() => getMe()),
  ]);
  const publicGatewayUrl = process.env.NEXT_PUBLIC_API_GATEWAY_URL?.trim() || gatewayBaseUrl();

  return (
    <>
      <PageHeader
        title="CRMs, <30s Speed-to-Lead & Webhooks"
        subtitle="Connect your existing CRM, Google Sheet, or website widget so every incoming lead is dialled automatically in under 30 seconds."
      />

      <InstantTriggerKit
        tenantId={meRes.data?.tenant_id ?? ""}
        gatewayUrl={publicGatewayUrl}
        agents={agentsRes.data ?? []}
      />

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Connect a Native CRM</h2>
        <form action={connectCrmAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>CRM / Platform</span>
              <select name="provider" defaultValue="ZOHO_CRM">
                {CRM_CATALOG.map((c) => (
                  <option key={c.key} value={c.key}>
                    {c.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Webhook HMAC Secret</span>
              <input
                name="webhook_secret"
                type="password"
                placeholder="Shared signing secret (recommended)"
              />
            </label>
            <label className="field">
              <span>Speed-to-Lead AI Agent</span>
              <select name="agent_id" defaultValue="">
                <option value="">Default Team Agent</option>
                {(agentsRes.data ?? []).map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.name} ({a.persona_name})
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Default Language</span>
              <select name="default_language" defaultValue="en-IN">
                <option value="en-IN">Indian English (en-IN)</option>
                <option value="te-IN">Telugu (te-IN)</option>
                <option value="hi-IN">Hindi (hi-IN)</option>
              </select>
            </label>
          </div>
          <div className="row" style={{ justifyContent: "space-between" }}>
            <span className="mono muted" style={{ fontSize: 12 }}>
              Webhook URL: POST /v1/crm/&#123;PROVIDER&#125;/webhook?tenant_id=&lt;your-tenant-id&gt;
            </span>
            <button className="btn btn-primary" type="submit">
              Save CRM Connector
            </button>
          </div>
        </form>
        {intRes.error ? <ErrorNotice error={intRes.error} /> : null}
        {intRes.data && intRes.data.length > 0 ? (
          <div className="table-wrap" style={{ marginTop: 14 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Provider</th>
                  <th>Status</th>
                  <th>Language</th>
                  <th>Updated (IST)</th>
                </tr>
              </thead>
              <tbody>
                {intRes.data.map((i) => (
                  <tr key={i.integration_id}>
                    <td>
                      <strong>{i.provider}</strong>
                    </td>
                    <td>
                      <StatusPill status={i.status} />
                    </td>
                    <td className="mono">{String(i.config?.default_language ?? "en-IN")}</td>
                    <td className="mono">{formatDateTimeIST(i.updated_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>Outbound Outcome Webhooks</h2>
        <form action={addWebhookAction} style={{ display: "grid", gap: 12, marginBottom: 14 }}>
          <div className="form-grid">
            <label className="field">
              <span>HTTPS Destination URL</span>
              <input name="url" type="url" placeholder="https://crm.example.in/arohha-events" required />
            </label>
            <label className="field">
              <span>Signing Secret (min 16 chars)</span>
              <input name="secret" type="password" minLength={16} required />
            </label>
          </div>
          <div>
            <button className="btn btn-primary" type="submit">
              Add Webhook Endpoint
            </button>
          </div>
        </form>
        {whRes.error ? <ErrorNotice error={whRes.error} /> : null}
        {whRes.data && whRes.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Endpoint URL</th>
                  <th>Events</th>
                  <th>Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {whRes.data.map((w) => (
                  <tr key={w.webhook_endpoint_id}>
                    <td className="mono">{w.url}</td>
                    <td className="mono">{w.events.join(", ")}</td>
                    <td>
                      <StatusPill status={w.is_active ? "ACTIVE" : "PAUSED"} />
                    </td>
                    <td>
                      {w.is_active ? (
                        <form action={disableWebhookAction}>
                          <input type="hidden" name="endpoint_id" value={w.webhook_endpoint_id} />
                          <button className="btn" type="submit">
                            Disable
                          </button>
                        </form>
                      ) : (
                        <span className="muted">Disabled</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : null}
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 12px", fontSize: 16 }}>API Keys</h2>
        <form action={createKeyAction} className="row" style={{ marginBottom: 14 }}>
          <input
            name="name"
            placeholder="Lead Pipeline Production Key"
            required
            style={{
              flex: 1,
              minWidth: 220,
              padding: "8px 12px",
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              color: "var(--text)",
            }}
          />
          <button className="btn btn-primary" type="submit">
            Issue New Key
          </button>
        </form>
        {keyRes.error ? <ErrorNotice error={keyRes.error} /> : null}
        {keyRes.data && keyRes.data.length > 0 ? (
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Name</th>
                  <th>Prefix</th>
                  <th>Last Used</th>
                  <th>Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {keyRes.data.map((k) => (
                  <tr key={k.key_id}>
                    <td>{k.name}</td>
                    <td className="mono">{k.key_prefix}...</td>
                    <td className="mono">{formatDateTimeIST(k.last_used_at)}</td>
                    <td>
                      <StatusPill status={k.revoked_at ? "SUSPENDED" : "ACTIVE"} />
                    </td>
                    <td>
                      {!k.revoked_at ? (
                        <form action={revokeKeyAction}>
                          <input type="hidden" name="key_id" value={k.key_id} />
                          <button className="btn" type="submit">
                            Revoke
                          </button>
                        </form>
                      ) : (
                        <span className="muted">Revoked</span>
                      )}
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
