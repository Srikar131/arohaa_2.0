import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { VoiceTextarea } from "@/components/mic-input";
import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  activateFactGraph,
  createManualFactGraph,
  getMe,
  ingestWebsiteUrl,
  listFactGraphs,
} from "@/lib/customer-api";
import { formatDateTimeIST } from "@/lib/format";

export const dynamic = "force-dynamic";

function parseItemsText(raw: string): Array<Record<string, unknown>> {
  const items: Array<Record<string, unknown>> = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const parts = trimmed.split("|").map((p) => p.trim());
    const name = parts[0];
    if (!name) continue;
    const priceInr = Number((parts[1] ?? "0").replace(/[^0-9]/g, "")) || 0;
    const durationMins = parts[2] ? Number(parts[2].replace(/[^0-9]/g, "")) || undefined : undefined;
    const synonyms = parts[3]
      ? parts[3]
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean)
      : [name.toLowerCase()];
    items.push({
      name,
      price_inr: priceInr,
      duration_mins: durationMins,
      synonyms,
    });
  }
  return items;
}

function parsePoliciesText(raw: string): Array<Record<string, unknown>> {
  const out: Array<Record<string, unknown>> = [];
  for (const line of raw.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed) continue;
    const parts = trimmed.split("|").map((p) => p.trim());
    const key = parts[0];
    if (!key) continue;
    const rawVal = (parts[1] ?? "yes").toLowerCase();
    const value =
      rawVal === "escalate" || rawVal === "unsure"
        ? "UNSPECIFIED_ESCALATE"
        : rawVal === "yes" || rawVal === "true" || rawVal === "1";
    out.push({
      key,
      label: key.replaceAll("_", " "),
      value,
      sentence_en: parts[2] || "",
    });
  }
  return out;
}

async function saveManualFactsAction(form: FormData) {
  "use server";
  const openTime = String(form.get("open_time") ?? "09:30").trim();
  const closeTime = String(form.get("close_time") ?? "20:00").trim();
  const sundayOpen = form.get("sunday_open") === "yes";
  const dayWin = [{ open: openTime, close: closeTime }];
  const schedule = {
    mon: dayWin,
    tue: dayWin,
    wed: dayWin,
    thu: dayWin,
    fri: dayWin,
    sat: dayWin,
    sun: sundayOpen ? dayWin : [],
  };

  const items = parseItemsText(String(form.get("items_text") ?? ""));
  const policies = parsePoliciesText(String(form.get("policies_text") ?? ""));
  const aboutLines = String(form.get("about_text") ?? "")
    .split(/\r?\n/)
    .map((l) => l.trim())
    .filter(Boolean);

  let ok = false;
  let errMsg = "Could not save business facts.";
  try {
    await createManualFactGraph({
      brand_name: String(form.get("brand_name") ?? "").trim() || undefined,
      persona_name: String(form.get("persona_name") ?? "Sri").trim(),
      primary_language: String(form.get("primary_language") ?? "en-IN"),
      business_phone: String(form.get("business_phone") ?? "").trim() || undefined,
      address: {
        line1: String(form.get("address_line1") ?? "").trim(),
        city: String(form.get("address_city") ?? "").trim(),
        state: String(form.get("address_state") ?? "").trim(),
        pincode: String(form.get("address_pincode") ?? "").trim(),
      },
      schedule,
      items,
      policies,
      bargaining_policy: String(form.get("bargaining_policy") ?? "ZERO_DISCOUNT"),
      max_discount_pct: Number(form.get("max_discount_pct") ?? 0) || 0,
      callback_sla_minutes: Number(form.get("callback_sla_minutes") ?? 60) || 60,
      about_lines: aboutLines,
      activate: true,
    });
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/knowledge?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/knowledge");
  revalidatePath("/portal/leads");
  redirect("/portal/knowledge?saved=facts");
}

async function ingestUrlAction(form: FormData) {
  "use server";
  const url = String(form.get("url") ?? "").trim();
  if (!url) {
    redirect("/portal/knowledge?error=Enter%20a%20valid%20website%20URL.");
  }
  let ok = false;
  let errMsg = "Could not extract facts from that URL.";
  try {
    await ingestWebsiteUrl(url);
    ok = true;
  } catch (err) {
    errMsg = err instanceof Error ? err.message : errMsg;
  }
  if (!ok) {
    redirect(`/portal/knowledge?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/knowledge");
  redirect("/portal/knowledge?saved=url");
}

async function activateAction(form: FormData) {
  "use server";
  const id = String(form.get("fact_graph_id") ?? "").trim();
  if (id) {
    await activateFactGraph(id);
  }
  revalidatePath("/portal/knowledge");
  revalidatePath("/portal/leads");
  redirect("/portal/knowledge?saved=activated");
}

export default async function KnowledgePage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; saved?: string; welcome?: string }>;
}) {
  const { error, saved, welcome } = await searchParams;
  const [loaded, meRes] = await Promise.all([tryLoad(() => listFactGraphs()), tryLoad(() => getMe())]);
  const me = meRes.data;

  return (
    <>
      <PageHeader
        title="Step 1: Business Profile & Verified Facts"
        subtitle="Type or dictate with your microphone. Your AI agent only quotes prices, hours, address, and policies saved here."
      >
        {me?.active_fact_version !== null ? (
          <Link className="btn btn-primary" href="/portal/agents">
            Next: Step 2 — AI Agent Team →
          </Link>
        ) : null}
      </PageHeader>

      {welcome ? (
        <p className="notice">
          Welcome! Step 1: Save your business details, prices, and policies below so your AI agent is ready to take and place calls.
        </p>
      ) : null}
      {error ? (
        <p className="notice" role="alert">
          {error}
        </p>
      ) : null}
      {saved ? (
        <p className="notice">
          {saved === "facts"
            ? "Business Fact-Graph compiled and activated for live calls."
            : saved === "url"
              ? "Website draft created. Click 'Set Active' in the version list below to make it live."
              : "Fact-Graph version activated."}
        </p>
      ) : null}

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Enter Business Details, Catalog & Policies</h2>
        <form action={saveManualFactsAction} style={{ display: "grid", gap: 12 }}>
          <div className="form-grid">
            <label className="field">
              <span>Business Brand Name</span>
              <input name="brand_name" defaultValue={me?.spoken_brand_name ?? ""} required />
            </label>
            <label className="field">
              <span>AI Assistant Name</span>
              <input name="persona_name" defaultValue="Sri" required />
            </label>
            <label className="field">
              <span>Primary Language</span>
              <select name="primary_language" defaultValue="te-IN">
                <option value="te-IN">Telugu (te-IN)</option>
                <option value="hi-IN">Hindi (hi-IN)</option>
                <option value="en-IN">Indian English (en-IN)</option>
              </select>
            </label>
            <label className="field">
              <span>Public Contact Phone</span>
              <input name="business_phone" defaultValue={me?.owner_mobile_e164 ?? ""} placeholder="+919876543210" />
            </label>
          </div>

          <div className="form-grid">
            <label className="field">
              <span>Address Line</span>
              <input name="address_line1" defaultValue="Road No 12, Banjara Hills" required />
            </label>
            <label className="field">
              <span>City</span>
              <input name="address_city" defaultValue="Hyderabad" required />
            </label>
            <label className="field">
              <span>State</span>
              <input name="address_state" defaultValue="Telangana" required />
            </label>
            <label className="field">
              <span>Pincode (6 digits)</span>
              <input name="address_pincode" defaultValue="500034" pattern="[1-9][0-9]{5}" required />
            </label>
          </div>

          <div className="form-grid">
            <label className="field">
              <span>Opens At (24h HH:MM)</span>
              <input name="open_time" defaultValue="09:30" pattern="([01][0-9]|2[0-3]):[0-5][0-9]" required />
            </label>
            <label className="field">
              <span>Closes At (24h HH:MM)</span>
              <input name="close_time" defaultValue="20:00" pattern="([01][0-9]|2[0-3]):[0-5][0-9]" required />
            </label>
            <label className="field">
              <span>Open on Sundays?</span>
              <select name="sunday_open" defaultValue="no">
                <option value="no">Closed on Sunday</option>
                <option value="yes">Open on Sunday</option>
              </select>
            </label>
            <label className="field">
              <span>Callback SLA (minutes)</span>
              <input type="number" name="callback_sla_minutes" defaultValue={30} min={5} max={1440} />
            </label>
          </div>

          <VoiceTextarea
            label="Services & Prices (one per line: Name | Price INR | Optional Duration Mins | Optional Synonyms)"
            name="items_text"
            rows={4}
            defaultValue={"General Consultation | 500 | 30 | checkup, consultation, doctor visit\nDental Scaling | 1200 | 45 | cleaning, scaling, polishing"}
            required
            appendSeparator={"\n"}
            hint="Use Speak (Mic) to dictate offerings, then format as Name | Price INR."
          />

          <VoiceTextarea
            label="Policies (one per line: key | yes/no/escalate | Optional spoken English sentence)"
            name="policies_text"
            rows={3}
            defaultValue={"parking_available | yes | Yes, free customer parking is available.\nhome_visit | no | No, home visit is not available right now.\nupi_accepted | yes | Yes, we accept UPI and card payments."}
            appendSeparator={"\n"}
          />

          <div className="form-grid">
            <label className="field">
              <span>Discount Policy</span>
              <select name="bargaining_policy" defaultValue="ZERO_DISCOUNT">
                <option value="ZERO_DISCOUNT">Fixed Prices (No Discount)</option>
                <option value="ALLOW_UP_TO_X_PCT">Allow Discount up to %</option>
              </select>
            </label>
            <label className="field">
              <span>Max Discount % (if allowed)</span>
              <input type="number" name="max_discount_pct" defaultValue={0} min={0} max={50} />
            </label>
          </div>

          <VoiceTextarea
            label="About Your Business (plain sentences without digits, one per line)"
            name="about_text"
            rows={3}
            defaultValue={"We provide specialist care with transparent pricing and warm service.\nCallers can book appointments in Telugu, Hindi, or English."}
            appendSeparator={"\n"}
            hint="Click Speak (Mic) and describe your business naturally in English, Hindi, or Telugu."
          />

          <div className="row" style={{ gap: 10 }}>
            <button className="btn btn-primary" type="submit">
              Save &amp; Activate Business Facts
            </button>
            {me?.active_fact_version !== null ? (
              <Link className="btn" href="/portal/agents">
                Next: Step 2 — Configure AI Agent Team →
              </Link>
            ) : null}
          </div>
        </form>
      </section>

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Or Import From Your Website URL</h2>
        <form action={ingestUrlAction} className="row">
          <input
            type="url"
            name="url"
            placeholder="https://yourbusiness.in/services-and-pricing"
            required
            style={{
              flex: 1,
              minWidth: 260,
              padding: "9px 12px",
              borderRadius: 8,
              border: "1px solid var(--border)",
              background: "var(--page)",
              color: "var(--text)",
            }}
          />
          <button className="btn" type="submit">
            Extract Facts & Draft Version
          </button>
        </form>
      </section>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {loaded.data && loaded.data.length === 0 ? (
        <EmptyState
          title="No Fact-Graph versions yet"
          detail="Save your business details above to generate and activate your first zero-guess catalog."
        />
      ) : null}

      {loaded.data && loaded.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Version</th>
                <th>Status</th>
                <th>Prices</th>
                <th>Created (IST)</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {loaded.data.map((fg) => (
                <tr key={fg.fact_graph_id}>
                  <td className="mono">v{fg.version_number}</td>
                  <td>
                    <StatusPill status={fg.status} />
                  </td>
                  <td>{Object.keys(fg.entity_price_map ?? {}).length} items</td>
                  <td className="mono">{formatDateTimeIST(fg.created_at)}</td>
                  <td>
                    {fg.status !== "ACTIVE" ? (
                      <form action={activateAction}>
                        <input type="hidden" name="fact_graph_id" value={fg.fact_graph_id} />
                        <button className="btn" type="submit">
                          Set Active
                        </button>
                      </form>
                    ) : (
                      <span className="muted" style={{ fontSize: 13 }}>
                        Live on calls
                      </span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}
    </>
  );
}
