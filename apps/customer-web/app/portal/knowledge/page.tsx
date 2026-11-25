import { revalidatePath } from "next/cache";

import { EmptyState, ErrorNotice, PageHeader, StatusPill, tryLoad } from "@/components/portal-ui";
import { activateFactGraph, ingestWebsiteUrl, listFactGraphs } from "@/lib/customer-api";
import { formatDateTimeIST } from "@/lib/format";

export const dynamic = "force-dynamic";

async function ingestUrlAction(form: FormData) {
  "use server";
  const url = String(form.get("url") ?? "").trim();
  if (url) {
    await ingestWebsiteUrl(url).catch(() => undefined);
  }
  revalidatePath("/portal/knowledge");
}

async function activateAction(form: FormData) {
  "use server";
  const id = String(form.get("fact_graph_id") ?? "").trim();
  if (id) {
    await activateFactGraph(id).catch(() => undefined);
  }
  revalidatePath("/portal/knowledge");
}

export default async function KnowledgePage() {
  const loaded = await tryLoad(() => listFactGraphs());

  return (
    <>
      <PageHeader
        title="Fact-Graph Knowledge & URL Ingestor"
        subtitle="Agents only quote prices, hours, and policies verified here—guaranteeing zero hallucination."
      />

      <section className="card">
        <h2 style={{ margin: "0 0 10px", fontSize: 16 }}>Import Website Into Fact-Graph</h2>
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
          <button className="btn btn-primary" type="submit">
            Extract Facts & Draft Version
          </button>
        </form>
      </section>

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}
      {loaded.data && loaded.data.length === 0 ? (
        <EmptyState
          title="No Fact-Graph versions yet"
          detail="Paste your business website above to generate your first zero-guess verified catalog."
        />
      ) : null}

      {loaded.data && loaded.data.length > 0 ? (
        <div className="table-wrap">
          <table className="table">
            <thead>
              <tr>
                <th>Version</th>
                <th>Status</th>
                <th>Prices Found</th>
                <th>Hours</th>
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
                  <td>{fg.hours_map?.business_hours ?? "—"}</td>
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
