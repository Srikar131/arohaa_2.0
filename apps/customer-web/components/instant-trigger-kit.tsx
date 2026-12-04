"use client";

import {
  ArrowRight,
  Browser,
  CheckCircle,
  FlowArrow,
  Megaphone,
  PaperPlaneTilt,
  Phone,
  Table,
  WarningCircle,
} from "@phosphor-icons/react";
import Link from "next/link";
import { type ReactNode, useMemo, useState } from "react";

import { CopyButton } from "@/components/copy-button";

interface AgentOption {
  agent_id: string;
  name: string;
  persona_name: string;
  primary_language: string;
}

type SourceTab = "sheets" | "website" | "webhook" | "ads";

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

const LANGUAGE_NAMES: Record<string, string> = {
  "en-IN": "English",
  "hi-IN": "Hindi",
  "te-IN": "Telugu",
  "ta-IN": "Tamil",
  "kn-IN": "Kannada",
  "ml-IN": "Malayalam",
  "mr-IN": "Marathi",
  "bn-IN": "Bengali",
  "gu-IN": "Gujarati",
};

const SOURCES: Array<{ id: SourceTab; label: string; icon: ReactNode }> = [
  {
    id: "sheets",
    label: "Google Sheet",
    icon: <Table size={15} aria-hidden />,
  },
  {
    id: "website",
    label: "Website form",
    icon: <Browser size={15} aria-hidden />,
  },
  {
    id: "webhook",
    label: "Zapier or any app",
    icon: <FlowArrow size={15} aria-hidden />,
  },
  {
    id: "ads",
    label: "Meta ads and IndiaMART",
    icon: <Megaphone size={15} aria-hidden />,
  },
];

const SAMPLE_WEBHOOK = {
  name: "Priya Sharma",
  phone: "+919876543210",
  service: "Root canal consultation",
  note: "Asked for an afternoon callback",
  language: "en-IN",
};

function useLeadUrls(tenantId: string, gatewayUrl: string) {
  const tid = tenantId || "YOUR_ACCOUNT_ID";
  const base = gatewayUrl.replace(/\/+$/, "");
  return useMemo(
    () => ({
      GOOGLE_SHEETS: `${base}/v1/crm/GOOGLE_SHEETS/webhook?tenant_id=${tid}`,
      WEBSITE_WIDGET: `${base}/v1/crm/WEBSITE_WIDGET/webhook?tenant_id=${tid}`,
      GENERIC_WEBHOOK: `${base}/v1/crm/GENERIC_WEBHOOK/webhook?tenant_id=${tid}`,
      META_LEAD_ADS: `${base}/v1/crm/META_LEAD_ADS/webhook?tenant_id=${tid}`,
      INDIAMART: `${base}/v1/crm/INDIAMART/webhook?tenant_id=${tid}`,
    }),
    [base, tid],
  );
}

function UrlRow({ label, url }: { label: string; url: string }) {
  return (
    <div className="stack-sm">
      <span style={{ fontSize: 13, fontWeight: 550 }}>{label}</span>
      <div
        className="inset spread"
        style={{ gap: 10, padding: "8px 10px 8px 12px" }}
      >
        <span
          className="mono"
          style={{ fontSize: 12, overflowWrap: "anywhere", minWidth: 0 }}
        >
          {url}
        </span>
        <CopyButton text={url} label="Copy" ariaLabel={`Copy ${label}`} />
      </div>
    </div>
  );
}

function CodeBlock({ code, label }: { code: string; label: string }) {
  return (
    <div className="code-block">
      <div className="code-block-head">
        <span>{label}</span>
        <CopyButton text={code} label="Copy code" ariaLabel={`Copy ${label}`} />
      </div>
      <pre>
        <code>{code}</code>
      </pre>
    </div>
  );
}

/** Where leads can come from, with the exact URL and code for each source. */
export function LeadSourceKit({
  tenantId,
  gatewayUrl,
}: {
  tenantId: string;
  gatewayUrl: string;
}) {
  const [tab, setTab] = useState<SourceTab>("sheets");
  const urls = useLeadUrls(tenantId, gatewayUrl);

  const sheetsScript = `/** Arohha: call every new row within 30 seconds.
 * Paste into Extensions > Apps Script, then add a trigger: onLeadRowAdded, From spreadsheet, On change.
 * Columns: A name, B phone, C service, D note. */
function onLeadRowAdded(e) {
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getActiveSheet();
  var row = e && e.range ? e.range.getRow() : sheet.getLastRow();
  if (row <= 1) return; // header row
  var v = sheet.getRange(row, 1, 1, 4).getValues()[0];
  var phone = String(v[1] || "").trim();
  if (!phone) return;
  UrlFetchApp.fetch("${urls.GOOGLE_SHEETS}", {
    method: "post",
    contentType: "application/json",
    headers: { "Authorization": "Bearer YOUR_AROHHA_API_KEY" },
    payload: JSON.stringify({
      sheet_name: sheet.getName(),
      row_number: row,
      values: { name: String(v[0] || ""), phone: phone, service: String(v[2] || ""), note: String(v[3] || "") }
    })
  });
}`;

  const websiteSnippet = `<!-- Arohha callback form. Paste before </body>. -->
<form id="arohha-callback-form">
  <input name="name" placeholder="Your name" required />
  <input name="phone" placeholder="Mobile number" required />
  <input name="service" placeholder="What are you looking for?" />
  <button type="submit">Call me back</button>
</form>
<script>
document.getElementById("arohha-callback-form").addEventListener("submit", async function (ev) {
  ev.preventDefault();
  var fd = new FormData(ev.target);
  await fetch("${urls.WEBSITE_WIDGET}", {
    method: "POST",
    headers: { "Content-Type": "application/json", "Authorization": "Bearer YOUR_AROHHA_API_KEY" },
    body: JSON.stringify({ name: fd.get("name"), phone: fd.get("phone"), service: fd.get("service"), page_url: location.href })
  });
  ev.target.innerHTML = "<p>Thank you. We are calling you now.</p>";
});
</script>`;

  const curlSnippet = `curl -X POST "${urls.GENERIC_WEBHOOK}" \\
  -H "Content-Type: application/json" \\
  -H "Authorization: Bearer YOUR_AROHHA_API_KEY" \\
  -d '${JSON.stringify(SAMPLE_WEBHOOK)}'`;

  return (
    <section className="panel" aria-labelledby="lead-sources-title">
      <div className="panel-head">
        <div>
          <h2 className="panel-title" id="lead-sources-title">
            Connect where your leads come from
          </h2>
          <p className="panel-sub">
            Each source sends new enquiries to Arohha. Replace
            YOUR_AROHHA_API_KEY with a key from the API keys card.
          </p>
        </div>
      </div>
      <div className="tabs" role="tablist" aria-label="Lead sources">
        {SOURCES.map((s) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            id={`source-tab-${s.id}`}
            aria-selected={tab === s.id}
            aria-controls="source-panel"
            className="tab-link"
            onClick={() => setTab(s.id)}
          >
            {s.icon}
            {s.label}
          </button>
        ))}
      </div>
      <div
        className="panel-body stack"
        role="tabpanel"
        id="source-panel"
        aria-labelledby={`source-tab-${tab}`}
      >
        {tab === "sheets" ? (
          <>
            <ol className="plain-steps">
              <li>Open your lead sheet, then Extensions, then Apps Script.</li>
              <li>
                Paste the code below and put your API key in place of
                YOUR_AROHHA_API_KEY.
              </li>
              <li>
                Add a trigger for onLeadRowAdded on change. New rows are called
                within about 30 seconds.
              </li>
            </ol>
            <CodeBlock code={sheetsScript} label="Apps Script" />
          </>
        ) : null}

        {tab === "website" ? (
          <>
            <ol className="plain-steps">
              <li>Paste this form on your contact or pricing page.</li>
              <li>Put your API key in place of YOUR_AROHHA_API_KEY.</li>
              <li>When a visitor submits it, your employee calls them back.</li>
            </ol>
            <p className="notice" data-tone="warn" style={{ margin: 0 }}>
              <WarningCircle size={18} weight="fill" aria-hidden />
              <span>
                Anyone can read a key placed in a web page. Create a separate
                key just for this form, and revoke it if you see calls you did
                not expect.
              </span>
            </p>
            <CodeBlock code={websiteSnippet} label="HTML and JavaScript" />
          </>
        ) : null}

        {tab === "webhook" ? (
          <>
            <p className="muted" style={{ margin: 0, fontSize: 13.5 }}>
              In Zapier, Pabbly, Make or your own system, send a POST request
              with the lead as JSON. Fields Arohha reads: name, phone, service,
              note and language.
            </p>
            <UrlRow label="Webhook address" url={urls.GENERIC_WEBHOOK} />
            <CodeBlock code={curlSnippet} label="Example request" />
          </>
        ) : null}

        {tab === "ads" ? (
          <>
            <UrlRow label="Meta lead ads" url={urls.META_LEAD_ADS} />
            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              Arohha reads the full name, phone number, campaign name and any
              service question from the lead form.
            </p>
            <UrlRow label="IndiaMART lead push" url={urls.INDIAMART} />
            <p className="muted" style={{ margin: 0, fontSize: 13 }}>
              Arohha reads the sender name, mobile, city, product and message
              from each enquiry.
            </p>
          </>
        ) : null}
      </div>
    </section>
  );
}

const TEST_SOURCES = [
  { value: "GENERIC_WEBHOOK", label: "Zapier or any app" },
  { value: "GOOGLE_SHEETS", label: "Google Sheet" },
  { value: "WEBSITE_WIDGET", label: "Website form" },
  { value: "META_LEAD_ADS", label: "Meta lead ads" },
  { value: "INDIAMART", label: "IndiaMART" },
];

/** Sends one lead through the same reader real sources use. A dry run only checks it; a live test calls the number. */
export function TestLead({
  agents,
  ownerMobile,
}: {
  agents: AgentOption[];
  ownerMobile: string;
}) {
  const [provider, setProvider] = useState("GENERIC_WEBHOOK");
  const [agentId, setAgentId] = useState(agents[0]?.agent_id ?? "");
  const [phone, setPhone] = useState(ownerMobile);
  const [name, setName] = useState("Test lead");
  const [note, setNote] = useState("Wants prices and the next free slot");
  const [pending, setPending] = useState<"dry" | "live" | null>(null);
  const [result, setResult] = useState<TriggerTestResult | null>(null);

  async function run(dryRun: boolean) {
    setPending(dryRun ? "dry" : "live");
    setResult(null);
    const payload: Record<string, unknown> =
      provider === "GOOGLE_SHEETS"
        ? {
            sheet_name: "Test sheet",
            row_number: 2,
            values: { name, phone, note },
          }
        : provider === "INDIAMART"
          ? {
              RESPONSE: {
                UNIQUE_QUERY_ID: "TEST-1",
                SENDER_NAME: name,
                SENDER_MOBILE: phone,
                QUERY_PRODUCT_NAME: note,
              },
            }
          : provider === "META_LEAD_ADS"
            ? {
                campaign_name: "Test ad",
                field_data: [
                  { name: "full_name", values: [name] },
                  { name: "phone_number", values: [phone] },
                  { name: "interest", values: [note] },
                ],
              }
            : provider === "WEBSITE_WIDGET"
              ? {
                  name,
                  phone,
                  service: note,
                  page_url: "https://example.in/contact",
                }
              : { name, phone, note, language: "en-IN" };
    try {
      const resp = await fetch("/api/integrations/test-trigger", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          provider,
          payload,
          agent_id: agentId || null,
          dry_run: dryRun,
        }),
      });
      const parsed = (await resp.json().catch(() => ({}))) as TriggerTestResult;
      setResult(
        resp.ok
          ? parsed
          : {
              error:
                parsed.error ??
                `The test did not go through (HTTP ${resp.status}).`,
            },
      );
    } catch {
      setResult({
        error: "Could not reach Arohha. Check your connection and try again.",
      });
    } finally {
      setPending(null);
    }
  }

  const phoneReady = phone.replace(/\D/g, "").length >= 10;

  return (
    <section className="panel" id="test" aria-labelledby="test-lead-title">
      <div className="panel-head">
        <div>
          <h2 className="panel-title" id="test-lead-title">
            <PaperPlaneTilt size={16} aria-hidden /> Send a test lead
          </h2>
          <p className="panel-sub">
            Check how Arohha reads a lead, or have your employee call your own
            phone.
          </p>
        </div>
      </div>
      <div className="panel-body stack">
        <div className="form-grid">
          <label className="field">
            <span>Comes from</span>
            <select
              className="select"
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
            >
              {TEST_SOURCES.map((s) => (
                <option key={s.value} value={s.value}>
                  {s.label}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Employee who calls</span>
            <select
              className="select"
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
            >
              <option value="">Your default employee</option>
              {agents.map((a) => (
                <option key={a.agent_id} value={a.agent_id}>
                  {a.persona_name}, {a.name}
                </option>
              ))}
            </select>
          </label>
          <label className="field">
            <span>Name</span>
            <input
              className="input"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="field">
            <span>Phone to call</span>
            <input
              className="input tabular"
              value={phone}
              onChange={(e) => setPhone(e.target.value)}
              placeholder="Your own mobile"
              inputMode="tel"
            />
          </label>
        </div>
        <label className="field">
          <span>What they asked about</span>
          <input
            className="input"
            value={note}
            onChange={(e) => setNote(e.target.value)}
          />
        </label>
        <p className="faint" style={{ margin: 0, fontSize: 12.5 }}>
          A live test calls this number within about 30 seconds during calling
          hours and uses your credits. Use your own phone.
        </p>
        <div className="cluster">
          <button
            type="button"
            className="btn"
            disabled={pending !== null}
            onClick={() => run(true)}
          >
            <CheckCircle size={15} aria-hidden />
            {pending === "dry" ? "Checking..." : "Check the format"}
          </button>
          <button
            type="button"
            className="btn btn-primary"
            disabled={pending !== null || !phoneReady}
            onClick={() => run(false)}
          >
            <Phone size={15} weight="fill" aria-hidden />
            {pending === "live" ? "Sending..." : "Call this number now"}
          </button>
        </div>

        {result ? (
          result.error ? (
            <p
              className="notice"
              data-tone="bad"
              role="alert"
              style={{ margin: 0 }}
            >
              <WarningCircle size={18} weight="fill" aria-hidden />
              <span>{result.error}</span>
            </p>
          ) : (
            <div
              className="notice"
              data-tone="ok"
              role="status"
              style={{ margin: 0 }}
            >
              <CheckCircle size={18} weight="fill" aria-hidden />
              <div className="stack-sm" style={{ gap: 6 }}>
                <strong>
                  {result.dry_run
                    ? "Arohha can read this lead."
                    : `Lead added. Your employee calls ${result.phone_e164 ?? "them"} shortly.`}
                </strong>
                <dl className="kv" style={{ fontSize: 13 }}>
                  <dt>Name</dt>
                  <dd>{result.customer_name || "Not given"}</dd>
                  <dt>Phone</dt>
                  <dd className="tabular">{result.phone_e164}</dd>
                  <dt>Will talk about</dt>
                  <dd>{result.call_objective}</dd>
                  {result.language_preference ? (
                    <>
                      <dt>Language</dt>
                      <dd>
                        {LANGUAGE_NAMES[result.language_preference] ??
                          result.language_preference}
                      </dd>
                    </>
                  ) : null}
                </dl>
                {!result.dry_run ? (
                  <Link href="/portal/leads" style={{ fontWeight: 600 }}>
                    Follow it on Leads <ArrowRight size={12} aria-hidden />
                  </Link>
                ) : null}
              </div>
            </div>
          )
        ) : null}
      </div>
    </section>
  );
}
