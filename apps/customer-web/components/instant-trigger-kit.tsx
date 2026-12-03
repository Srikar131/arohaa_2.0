"use client";

import { useMemo, useState } from "react";

interface AgentOption {
  agent_id: string;
  name: string;
  persona_name: string;
  primary_language: string;
}

interface InstantTriggerKitProps {
  tenantId: string;
  gatewayUrl: string;
  agents: AgentOption[];
}

type KitTab = "sheets" | "website" | "webhook" | "ads" | "test";

interface TriggerTestResult {
  accepted?: boolean;
  dry_run?: boolean;
  provider?: string;
  lead_id?: string;
  phone_e164?: string;
  customer_name?: string;
  call_objective?: string;
  language_preference?: string;
  sla_target_seconds?: number;
  speed_to_lead_latency_ms?: number;
  error?: string;
}

const SAMPLE_PAYLOADS: Record<string, Record<string, unknown>> = {
  GENERIC_WEBHOOK: {
    name: "Priya Sharma",
    phone: "+919876543210",
    service: "Root Canal Consultation",
    note: "Requested urgent afternoon callback",
    language: "en-IN",
  },
  GOOGLE_SHEETS: {
    sheet_name: "October Enquiries",
    row_number: 14,
    values: {
      name: "Kiran Reddy",
      phone: "9876543211",
      service: "2BHK Flat Visit",
      note: "Saw Diwali offer banner",
      language: "te-IN",
    },
  },
  WEBSITE_WIDGET: {
    name: "Ananya Verma",
    phone: "+919876543212",
    service: "Bridal Makeup Package",
    message: "Call me with weekend package pricing",
    page_url: "https://example.in/pricing",
    utm_source: "google_ads",
  },
  META_LEAD_ADS: {
    campaign_name: "Hyderabad Dental Implants",
    form_name: "Instant Callback Form",
    field_data: [
      { name: "full_name", values: ["Suresh Babu"] },
      { name: "phone_number", values: ["+919876543213"] },
      { name: "service", values: ["Full Arch Implant"] },
    ],
  },
  INDIAMART: {
    RESPONSE: {
      UNIQUE_QUERY_ID: "IM-998811",
      SENDER_NAME: "Rakesh Traders",
      SENDER_MOBILE: "9876543214",
      SENDER_CITY: "Vijayawada",
      QUERY_PRODUCT_NAME: "5 kW Solar Inverter",
      QUERY_MESSAGE: "Need wholesale quote for 10 units",
    },
  },
};

export function InstantTriggerKit({ tenantId, gatewayUrl, agents }: InstantTriggerKitProps) {
  const [activeTab, setActiveTab] = useState<KitTab>("sheets");
  const [copiedId, setCopiedId] = useState<string | null>(null);
  const [provider, setProvider] = useState<string>("GENERIC_WEBHOOK");
  const [agentId, setAgentId] = useState<string>(agents[0]?.agent_id ?? "");
  const [phone, setPhone] = useState<string>("+919876543210");
  const [name, setName] = useState<string>("Test Customer");
  const [note, setNote] = useState<string>("Requested pricing & availability callback");
  const [testing, setTesting] = useState<boolean>(false);
  const [result, setResult] = useState<TriggerTestResult | null>(null);

  const tid = tenantId || "<YOUR_TENANT_ID>";
  const base = gatewayUrl.replace(/\/+$/, "");

  const webhookUrls = useMemo(
    () => ({
      GOOGLE_SHEETS: `${base}/v1/crm/GOOGLE_SHEETS/webhook?tenant_id=${tid}`,
      WEBSITE_WIDGET: `${base}/v1/crm/WEBSITE_WIDGET/webhook?tenant_id=${tid}`,
      GENERIC_WEBHOOK: `${base}/v1/crm/GENERIC_WEBHOOK/webhook?tenant_id=${tid}`,
      META_LEAD_ADS: `${base}/v1/crm/META_LEAD_ADS/webhook?tenant_id=${tid}`,
      INDIAMART: `${base}/v1/crm/INDIAMART/webhook?tenant_id=${tid}`,
    }),
    [base, tid],
  );

  const sheetsScript = useMemo(
    () => `/** Paste into Extensions -> Apps Script in your Google Sheet. Add an Installable Trigger on Change/Edit. */
function onLeadRowAdded(e) {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  var row = e && e.range ? e.range.getRow() : sheet.getLastRow();
  if (row <= 1) return; // skip header row
  var values = sheet.getRange(row, 1, 1, 5).getValues()[0];
  var name = String(values[0] || "").trim();
  var phone = String(values[1] || "").trim();
  var service = String(values[2] || "").trim();
  var note = String(values[3] || "").trim();
  if (!phone) return;

  var payload = {
    sheet_name: sheet.getName(),
    row_number: row,
    values: { name: name, phone: phone, service: service, note: note }
  };
  UrlFetchApp.fetch("${webhookUrls.GOOGLE_SHEETS}", {
    method: "post",
    contentType: "application/json",
    headers: {
      "Authorization": "Bearer YOUR_AROHHA_API_KEY"
    },
    payload: JSON.stringify(payload)
  });
}`,
    [webhookUrls.GOOGLE_SHEETS],
  );

  const websiteSnippet = useMemo(
    () => `<!-- Paste on your landing page before </body> -->
<form id="arohha-callback-form">
  <input name="name" placeholder="Your Name" required />
  <input name="phone" placeholder="+91 Mobile Number" required />
  <input name="service" placeholder="Service Interested In" />
  <button type="submit">Request Instant Callback (<30s)</button>
</form>
<script>
document.getElementById("arohha-callback-form").addEventListener("submit", async function (ev) {
  ev.preventDefault();
  var fd = new FormData(ev.target);
  await fetch("${webhookUrls.WEBSITE_WIDGET}", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Authorization": "Bearer YOUR_AROHHA_API_KEY"
    },
    body: JSON.stringify({
      name: fd.get("name"),
      phone: fd.get("phone"),
      service: fd.get("service"),
      page_url: window.location.href
    })
  });
  alert("Calling your phone now!");
});
</script>`,
    [webhookUrls.WEBSITE_WIDGET],
  );

  const curlSnippet = useMemo(
    () => `curl -X POST "${webhookUrls.GENERIC_WEBHOOK}" \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer YOUR_AROHHA_API_KEY" \\
  -d '${JSON.stringify(SAMPLE_PAYLOADS.GENERIC_WEBHOOK)}'`,
    [webhookUrls.GENERIC_WEBHOOK],
  );

  async function copyText(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1800);
    } catch {
      // Clipboard API may be restricted on non-HTTPS origins.
    }
  }

  async function runTriggerTest(dryRun: boolean) {
    setTesting(true);
    setResult(null);
    const sampleBase = SAMPLE_PAYLOADS[provider] ?? SAMPLE_PAYLOADS.GENERIC_WEBHOOK;
    const customPayload: Record<string, unknown> =
      provider === "GOOGLE_SHEETS"
        ? { sheet_name: "Live Test Sheet", row_number: 2, values: { name, phone, note } }
        : provider === "INDIAMART"
          ? {
              RESPONSE: {
                UNIQUE_QUERY_ID: "TEST-IM-1",
                SENDER_NAME: name,
                SENDER_MOBILE: phone,
                QUERY_PRODUCT_NAME: note,
              },
            }
          : provider === "META_LEAD_ADS"
            ? {
                campaign_name: "Test Ad Campaign",
                field_data: [
                  { name: "full_name", values: [name] },
                  { name: "phone_number", values: [phone] },
                  { name: "interest", values: [note] },
                ],
              }
            : { ...sampleBase, name, phone, note };

    try {
      const resp = await fetch("/api/integrations/test-trigger", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider,
          payload: customPayload,
          agent_id: agentId || null,
          dry_run: dryRun,
        }),
      });
      const parsed = (await resp.json().catch(() => ({}))) as TriggerTestResult;
      if (!resp.ok) {
        setResult({ error: parsed.error ?? `Request failed (HTTP ${resp.status})` });
      } else {
        setResult(parsed);
      }
    } catch {
      setResult({ error: "Network error while sending test trigger." });
    } finally {
      setTesting(false);
    }
  }

  return (
    <section className="card" style={{ display: "grid", gap: 14 }}>
      <div>
        <h2 style={{ margin: "0 0 4px", fontSize: 16 }}>
          Instant Speed-to-Lead Setup Kits (&lt;30s Auto-Dial)
        </h2>
        <p className="muted" style={{ margin: 0, fontSize: 13 }}>
          Receive leads directly from Google Sheets, your website callback widget, Zapier/Pabbly/Make, Meta Lead Ads,
          or IndiaMART — and verify payload normalization live before going live.
        </p>
      </div>

      <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
        {[
          { id: "sheets" as const, label: "Google Sheets (Apps Script)" },
          { id: "website" as const, label: "Website Widget (HTML/JS)" },
          { id: "webhook" as const, label: "Webhook / Zapier / Pabbly" },
          { id: "ads" as const, label: "Meta Lead Ads & IndiaMART" },
          { id: "test" as const, label: "Send Test Trigger" },
        ].map((t) => (
          <button
            key={t.id}
            type="button"
            className={activeTab === t.id ? "btn btn-primary" : "btn"}
            style={{ padding: "6px 12px", fontSize: 13 }}
            onClick={() => setActiveTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </div>

      {activeTab === "sheets" ? (
        <div style={{ display: "grid", gap: 10 }}>
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <span className="mono" style={{ fontSize: 12 }}>
              Endpoint: {webhookUrls.GOOGLE_SHEETS}
            </span>
            <button
              type="button"
              className="btn"
              onClick={() => copyText("sheets-script", sheetsScript)}
            >
              {copiedId === "sheets-script" ? "Copied Script" : "Copy Apps Script"}
            </button>
          </div>
          <pre
            className="mono"
            style={{
              margin: 0,
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              fontSize: 12,
              overflowX: "auto",
              maxHeight: 260,
            }}
          >
            {sheetsScript}
          </pre>
        </div>
      ) : null}

      {activeTab === "website" ? (
        <div style={{ display: "grid", gap: 10 }}>
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <span className="mono" style={{ fontSize: 12 }}>
              Endpoint: {webhookUrls.WEBSITE_WIDGET}
            </span>
            <button
              type="button"
              className="btn"
              onClick={() => copyText("website-snippet", websiteSnippet)}
            >
              {copiedId === "website-snippet" ? "Copied HTML/JS" : "Copy Widget Snippet"}
            </button>
          </div>
          <pre
            className="mono"
            style={{
              margin: 0,
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              fontSize: 12,
              overflowX: "auto",
              maxHeight: 260,
            }}
          >
            {websiteSnippet}
          </pre>
        </div>
      ) : null}

      {activeTab === "webhook" ? (
        <div style={{ display: "grid", gap: 10 }}>
          <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
            <span className="mono" style={{ fontSize: 12 }}>
              POST {webhookUrls.GENERIC_WEBHOOK}
            </span>
            <button type="button" className="btn" onClick={() => copyText("curl", curlSnippet)}>
              {copiedId === "curl" ? "Copied cURL" : "Copy cURL Command"}
            </button>
          </div>
          <pre
            className="mono"
            style={{
              margin: 0,
              padding: 12,
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              fontSize: 12,
              overflowX: "auto",
            }}
          >
            {curlSnippet}
          </pre>
        </div>
      ) : null}

      {activeTab === "ads" ? (
        <div style={{ display: "grid", gap: 10, fontSize: 13 }}>
          <div style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)" }}>
            <strong>Meta Lead Ads Webhook URL</strong>
            <div className="row" style={{ justifyContent: "space-between", marginTop: 4, gap: 8 }}>
              <span className="mono" style={{ fontSize: 12 }}>
                {webhookUrls.META_LEAD_ADS}
              </span>
              <button
                type="button"
                className="btn"
                onClick={() => copyText("meta-url", webhookUrls.META_LEAD_ADS)}
              >
                {copiedId === "meta-url" ? "Copied" : "Copy URL"}
              </button>
            </div>
            <p className="muted" style={{ margin: "6px 0 0", fontSize: 12 }}>
              Automatically parses Meta Lead Ads <code>field_data</code> arrays (<code>full_name</code>,{" "}
              <code>phone_number</code>, <code>campaign_name</code>, <code>service</code>).
            </p>
          </div>
          <div style={{ padding: 10, borderRadius: 8, border: "1px solid var(--border)" }}>
            <strong>IndiaMART CRM Push API URL</strong>
            <div className="row" style={{ justifyContent: "space-between", marginTop: 4, gap: 8 }}>
              <span className="mono" style={{ fontSize: 12 }}>
                {webhookUrls.INDIAMART}
              </span>
              <button
                type="button"
                className="btn"
                onClick={() => copyText("indiamart-url", webhookUrls.INDIAMART)}
              >
                {copiedId === "indiamart-url" ? "Copied" : "Copy URL"}
              </button>
            </div>
            <p className="muted" style={{ margin: "6px 0 0", fontSize: 12 }}>
              Automatically parses IndiaMART <code>RESPONSE</code> fields (<code>SENDER_NAME</code>,{" "}
              <code>SENDER_MOBILE</code>, <code>QUERY_PRODUCT_NAME</code>, <code>SENDER_CITY</code>).
            </p>
          </div>
        </div>
      ) : null}

      {activeTab === "test" ? (
        <div style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Lead Source Format</span>
              <select value={provider} onChange={(e) => setProvider(e.target.value)}>
                <option value="GENERIC_WEBHOOK">Universal Webhook / Zapier / Pabbly</option>
                <option value="GOOGLE_SHEETS">Google Sheets</option>
                <option value="WEBSITE_WIDGET">Website Callback Widget</option>
                <option value="META_LEAD_ADS">Meta Lead Ads</option>
                <option value="INDIAMART">IndiaMART</option>
              </select>
            </label>
            <label className="field">
              <span>Target AI Employee</span>
              <select value={agentId} onChange={(e) => setAgentId(e.target.value)}>
                <option value="">Default Active Employee</option>
                {agents.map((a) => (
                  <option key={a.agent_id} value={a.agent_id}>
                    {a.persona_name} — {a.name} ({a.primary_language})
                  </option>
                ))}
              </select>
            </label>
            <label className="field">
              <span>Test Phone (+91...)</span>
              <input value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+919876543210" />
            </label>
            <label className="field">
              <span>Test Lead Name</span>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Ravi Kumar" />
            </label>
          </div>
          <label className="field">
            <span>Service / Note Context</span>
            <input value={note} onChange={(e) => setNote(e.target.value)} />
          </label>
          <div className="row" style={{ gap: 10, flexWrap: "wrap" }}>
            <button
              type="button"
              className="btn"
              disabled={testing}
              onClick={() => runTriggerTest(true)}
            >
              {testing ? "Testing..." : "Validate Payload (Dry Run)"}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={testing}
              onClick={() => runTriggerTest(false)}
            >
              {testing ? "Dispatching..." : "Queue Live Test Call (<30s)"}
            </button>
          </div>
          {result ? (
            result.error ? (
              <p className="notice" role="alert" style={{ margin: 0 }}>
                {result.error}
              </p>
            ) : (
              <div className="notice" data-tone="ok" style={{ margin: 0, display: "grid", gap: 4, fontSize: 13 }}>
                <strong>
                  {result.dry_run
                    ? `Payload normalized in ${result.speed_to_lead_latency_ms ?? 0}ms (dry run)`
                    : `Live Speed-to-Lead queued in ${result.speed_to_lead_latency_ms ?? 0}ms!`}
                </strong>
                <span>
                  Phone: <code className="mono">{result.phone_e164}</code> · Name: {result.customer_name}
                </span>
                <span>Objective passed to AI: {result.call_objective}</span>
                {result.lead_id ? <span className="mono">Lead ID: {result.lead_id}</span> : null}
              </div>
            )
          ) : null}
        </div>
      ) : null}
    </section>
  );
}
