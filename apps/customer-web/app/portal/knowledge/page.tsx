import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { KnowledgeStudio, type CatalogItemRow } from "@/components/knowledge-studio";
import { factFormInitial } from "@/lib/fact-form";
import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  activateFactGraph,
  createManualFactGraph,
  extractEntityPrice,
  getKnowledgeReadiness,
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
    const priceRaw = (parts[1] ?? "0").trim();
    const rangeMatch = priceRaw.match(/^(\d+)\s*-\s*(\d+)$/);
    const durationMins = parts[2] ? Number(parts[2].replace(/[^0-9]/g, "")) || undefined : undefined;
    const synonyms = parts[3]
      ? parts[3]
          .split(",")
          .map((s) => s.trim())
          .filter(Boolean)
      : [name.toLowerCase()];
    if (rangeMatch) {
      items.push({
        name,
        min_price_inr: Number(rangeMatch[1]),
        max_price_inr: Number(rangeMatch[2]),
        duration_mins: durationMins,
        synonyms,
      });
    } else {
      const priceInr = Number(priceRaw.replace(/[^0-9]/g, "")) || 0;
      items.push({
        name,
        price_inr: priceInr,
        duration_mins: durationMins,
        synonyms,
      });
    }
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
  let offers: Array<Record<string, unknown>> = [];
  const rawOffersJson = String(form.get("offers_json") ?? "").trim();
  if (rawOffersJson) {
    try {
      const parsed = JSON.parse(rawOffersJson);
      if (Array.isArray(parsed)) offers = parsed;
    } catch {
      offers = [];
    }
  }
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
      offers,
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
  searchParams: Promise<{ error?: string; saved?: string; welcome?: string; tab?: string }>;
}) {
  const { error, saved, welcome, tab } = await searchParams;
  const [loaded, meRes, readinessRes] = await Promise.all([
    tryLoad(() => listFactGraphs()),
    tryLoad(() => getMe()),
    tryLoad(() => getKnowledgeReadiness()),
  ]);
  const me = meRes.data;
  const readiness = readinessRes.data;
  const activeGraph = (loaded.data ?? []).find((g) => g.status === "ACTIVE") ?? (loaded.data ?? [])[0];
  const initialItems: CatalogItemRow[] = activeGraph
    ? Object.entries(activeGraph.entity_price_map ?? {}).map(([key, val]) => {
        const extracted = extractEntityPrice(val);
        return {
          name: key.replaceAll("_", " "),
          priceInr: extracted.priceInr || "0",
          durationMins: extracted.durationMins,
          synonyms: key.replaceAll("_", ", "),
        };
      })
    : [];

  return (
    <>
      <PageHeader
        title="Business Knowledge & Verified Facts"
        subtitle="Your AI employees only quote prices, timings, address, and policies saved here — anything else goes to Needs You."
      >
        {me?.active_fact_version !== null ? (
          <Link className="btn btn-primary" href="/portal/agents">
            Open AI Employees →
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

      <KnowledgeStudio
        brandName={me?.spoken_brand_name ?? ""}
        ownerMobile={me?.owner_mobile_e164 ?? ""}
        hasActiveFacts={me?.active_fact_version !== null}
        initialItems={initialItems}
        initial={factFormInitial(activeGraph)}
        readiness={readiness}
        initialTab={tab}
        saveManualFactsAction={saveManualFactsAction}
      />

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
