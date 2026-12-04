import { CheckCircle, ClockCounterClockwise, Confetti, Globe, Play, WarningCircle } from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { KnowledgeStudio, type CatalogItemRow } from "@/components/knowledge-studio";
import { factFormInitial } from "@/lib/fact-form";
import { ErrorNotice, PageHeader, Panel, tryLoad } from "@/components/portal-ui";
import {
  activateFactGraph,
  createManualFactGraph,
  extractEntityPrice,
  getKnowledgeReadiness,
  getMe,
  ingestWebsiteUrl,
  listAgents,
  listFactGraphs,
} from "@/lib/customer-api";
import { formatRelativeIST } from "@/lib/format";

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
  let errMsg = "Could not save your business knowledge.";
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
    redirect("/portal/knowledge?error=Enter%20a%20web%20address%20starting%20with%20https.");
  }
  let ok = false;
  let errMsg = "Could not read that page.";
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
  let errMsg: string | null = null;
  if (id) {
    try {
      await activateFactGraph(id);
    } catch (err) {
      errMsg = err instanceof Error ? err.message : "Could not switch versions.";
    }
  }
  if (errMsg) {
    redirect(`/portal/knowledge?error=${encodeURIComponent(errMsg)}`);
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
  const [loaded, meRes, readinessRes, agentsRes] = await Promise.all([
    tryLoad(() => listFactGraphs()),
    tryLoad(() => getMe()),
    tryLoad(() => getKnowledgeReadiness()),
    tryLoad(() => listAgents()),
  ]);
  const me = meRes.data;
  const readiness = readinessRes.data;
  const versions = loaded.data ?? [];
  const activeGraph = versions.find((g) => g.status === "ACTIVE") ?? versions[0];
  const firstAgent = agentsRes.data?.[0];
  const initialItems: CatalogItemRow[] = activeGraph
    ? Object.entries(activeGraph.entity_price_map ?? {}).map(([key, val]) => {
        const extracted = extractEntityPrice(val);
        // Keys are stored as upper snake case (DENTAL_CLEANING); show them as people write them.
        const words = key.replaceAll("_", " ").toLowerCase();
        return {
          name: words.charAt(0).toUpperCase() + words.slice(1),
          priceInr: extracted.priceInr || "0",
          durationMins: extracted.durationMins,
          synonyms: key.toLowerCase().replaceAll("_", ", "),
        };
      })
    : [];

  const aside = (
    <>
      <Panel
        title="Read a web page"
        icon={<Globe size={16} aria-hidden />}
        sub="Arohha reads your services or price page and saves a draft version. It goes live only when you choose it below."
      >
        <form action={ingestUrlAction} className="stack-sm">
          <label className="field">
            <span className="visually-hidden">Web page address</span>
            <input
              className="input"
              type="url"
              name="url"
              placeholder="https://yourbusiness.in/prices"
              required
            />
          </label>
          <button className="btn" type="submit">
            Read this page
          </button>
        </form>
      </Panel>

      <Panel title="Versions" icon={<ClockCounterClockwise size={16} aria-hidden />} flush>
        {loaded.error ? (
          <div className="panel-body">
            <ErrorNotice error={loaded.error} />
          </div>
        ) : versions.length === 0 ? (
          <p className="muted" style={{ margin: 0, padding: "14px 18px", fontSize: 13.5 }}>
            Your first save creates version 1 and puts it live.
          </p>
        ) : (
          <div className="list">
            {versions.map((fg) => {
              const live = fg.status === "ACTIVE";
              const services = Object.keys(fg.entity_price_map ?? {}).length;
              return (
                <div key={fg.fact_graph_id} className="list-row">
                  <span className="list-row-main">
                    <span className="list-row-title">
                      Version {fg.version_number}
                      {live ? (
                        <span className="badge" data-tone="ok" style={{ marginLeft: 8 }}>
                          Live
                        </span>
                      ) : null}
                    </span>
                    <span className="list-row-sub">
                      {services} {services === 1 ? "service" : "services"} · {formatRelativeIST(fg.created_at)}
                    </span>
                  </span>
                  {live ? null : (
                    <form action={activateAction}>
                      <input type="hidden" name="fact_graph_id" value={fg.fact_graph_id} />
                      <button className="btn btn-sm" type="submit">
                        Make live
                      </button>
                    </form>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </Panel>
    </>
  );

  return (
    <>
      <PageHeader
        title="Business knowledge"
        subtitle="The only facts your employees will say: prices, hours, address, offers and policies. Anything else goes to Needs you instead of a guess."
      >
        {firstAgent && me?.active_fact_version !== null ? (
          <Link className="btn" href={`/portal/agents/${firstAgent.agent_id}?tab=test`}>
            <Play size={16} weight="fill" aria-hidden /> Hear it in a test call
          </Link>
        ) : null}
      </PageHeader>

      {welcome ? (
        <p className="notice" data-tone="accent">
          <Confetti size={18} weight="fill" aria-hidden />
          <span>
            Welcome. Start by describing your business below, or fill in each section. Your employees can take real calls once
            this is saved.
          </span>
        </p>
      ) : null}
      {error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}
      {saved ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>
            {saved === "facts"
              ? "Saved. This version is now live on every call."
              : saved === "url"
                ? "Page read and saved as a draft version. Check it, then choose Make live under Versions."
                : "Version switched. Calls from now on use it."}
          </span>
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
        aside={aside}
      />
    </>
  );
}
