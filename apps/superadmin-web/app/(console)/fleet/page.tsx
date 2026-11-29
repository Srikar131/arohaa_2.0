import type { Metadata } from "next";
import { revalidatePath } from "next/cache";

import { attempt, Badge, PageHead, Problem } from "@/components/ui";
import {
  getDidNumbers,
  getSipTrunks,
  getTenants,
  seedDidPool,
  upsertDidNumber,
  upsertSipTrunk,
} from "@/lib/backend";
import { rupees, rupeesFromSubpaise } from "@/lib/format";

export const metadata: Metadata = { title: "Carrier Fleet" };
export const dynamic = "force-dynamic";

async function saveTrunkAction(form: FormData) {
  "use server";
  await upsertSipTrunk({
    name: String(form.get("name") ?? "").trim(),
    provider: String(form.get("provider") ?? "PLIVO"),
    direction: String(form.get("direction") ?? "BOTH"),
    sip_address: String(form.get("sip_address") ?? "").trim(),
    max_concurrent_channels: Math.max(1, Math.round(Number(form.get("max_concurrent_channels")) || 60)),
    max_cps: Math.max(1, Math.round(Number(form.get("max_cps")) || 10)),
    cost_per_minute_subpaise: Math.max(0, Math.round(Number(form.get("cost_per_minute_subpaise")) || 420000)),
    priority: Math.round(Number(form.get("priority")) || 100),
    is_active: true,
    health_status: "HEALTHY",
  }).catch(() => undefined);
  revalidatePath("/fleet");
}

async function saveDidAction(form: FormData) {
  "use server";
  const assigned = String(form.get("assigned_tenant_id") ?? "").trim();
  await upsertDidNumber({
    e164_number: String(form.get("e164_number") ?? "").trim(),
    number_type: String(form.get("number_type") ?? "DEDICATED_CITY_DID"),
    telecom_circle: String(form.get("telecom_circle") ?? "Telangana"),
    provider: String(form.get("provider") ?? "PLIVO"),
    sip_trunk_uri: String(form.get("sip_trunk_uri") ?? "").trim(),
    monthly_rental_cost_paise: Math.max(0, Math.round(Number(form.get("monthly_rental_cost_paise")) || 0)),
    assigned_tenant_id: assigned || null,
    status: "ACTIVE",
  }).catch(() => undefined);
  revalidatePath("/fleet");
}

async function seedPoolAction() {
  "use server";
  await seedDidPool().catch(() => undefined);
  revalidatePath("/fleet");
}

export default async function FleetPage() {
  const [trunksRes, numbersRes, tenantsRes] = await Promise.all([
    attempt(() => getSipTrunks()),
    attempt(() => getDidNumbers()),
    attempt(() => getTenants()),
  ]);

  return (
    <>
      <PageHead
        title="Multi-Carrier SIP Trunks & DID Inventory"
        lead="Least-cost routing (Plivo, Exotel vSIP, Vobiz, Tata Tele, Airtel IQ, BYOT) with channel caps and wholesale DID rentals."
      />

      <section className="section">
        <div className="panel">
          <div className="panel-head">
            <h2>Plivo Live Outbound &amp; Inbound Setup</h2>
          </div>
          <div className="panel-body stack">
            <p className="muted" style={{ margin: 0 }}>
              <strong>Outbound &amp; Bulk Calls:</strong> Active whenever Plivo SIP credentials and{" "}
              <span className="mono">CALLER_ID_E164</span> are present in <span className="mono">.secrets/voice.env</span>.
              Customer outbound leads default to <span className="mono">09:00–21:00 IST</span>; sovereign operator test runs and opted-in service/transactional campaigns with recipient consent can launch <span className="mono">24×7</span> from Tenant 360°.
            </p>
            <p className="muted" style={{ margin: 0 }}>
              <strong>Inbound SIP Calls:</strong> Set Plivo Origination URI to your Mumbai LiveKit SIP host port{" "}
              <span className="mono">5060</span>, open UDP/TCP <span className="mono">5060</span> in GCP firewall, and set{" "}
              <span className="mono">SIP_INBOUND_ALLOWED_CIDRS=13.52.9.0/25,18.214.109.128/25</span>. The voice worker auto-syncs the LiveKit inbound SIP trunk allowlist on startup.
            </p>
          </div>
        </div>
      </section>

      <section className="section">
        <div className="section-head">
          <h2>Provision / Update SIP Trunk</h2>
        </div>
        <form className="filters" action={saveTrunkAction}>
          <div className="field">
            <label htmlFor="trunk_name">Trunk Name</label>
            <input id="trunk_name" name="name" className="input mono" placeholder="plivo-mum-primary" required />
          </div>
          <div className="field">
            <label htmlFor="trunk_provider">Carrier</label>
            <select id="trunk_provider" name="provider" className="select">
              <option value="PLIVO">PLIVO</option>
              <option value="EXOTEL_VSIP">EXOTEL_VSIP</option>
              <option value="VOBIZ">VOBIZ</option>
              <option value="TATA_TELE">TATA_TELE</option>
              <option value="AIRTEL_IQ">AIRTEL_IQ</option>
              <option value="BYOT">BYOT</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="trunk_dir">Direction</label>
            <select id="trunk_dir" name="direction" className="select">
              <option value="BOTH">BOTH</option>
              <option value="OUTBOUND">OUTBOUND</option>
              <option value="INBOUND">INBOUND</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="sip_address">SIP URI / FQDN</label>
            <input id="sip_address" name="sip_address" className="input mono" placeholder="12345.zt.plivo.com" required />
          </div>
          <div className="field">
            <label htmlFor="channels">Max Channels</label>
            <input id="channels" name="max_concurrent_channels" type="number" defaultValue={120} className="input mono" />
          </div>
          <div className="field">
            <label htmlFor="cps">Max CPS</label>
            <input id="cps" name="max_cps" type="number" defaultValue={15} className="input mono" />
          </div>
          <div className="field">
            <label htmlFor="cost_sub">Subpaise / Min</label>
            <input
              id="cost_sub"
              name="cost_per_minute_subpaise"
              type="number"
              defaultValue={420000}
              className="input mono"
            />
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button className="btn btn-primary" type="submit">
              Save Trunk
            </button>
          </div>
        </form>
      </section>

      {trunksRes.error ? <Problem error={trunksRes.error} /> : null}
      {trunksRes.data ? (
        <section className="section">
          <div className="section-head">
            <h2>Active SIP Trunks (Sorted by LCR)</h2>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Trunk</th>
                  <th>Carrier</th>
                  <th>SIP Address</th>
                  <th>Capacity</th>
                  <th>Cost / Min</th>
                  <th>Priority</th>
                  <th>Health</th>
                </tr>
              </thead>
              <tbody>
                {trunksRes.data.map((t) => (
                  <tr key={t.trunk_id}>
                    <td className="mono">{t.name}</td>
                    <td>
                      {t.provider} ({t.direction})
                    </td>
                    <td className="mono">{t.sip_address}</td>
                    <td className="mono">
                      {t.max_concurrent_channels} ch • {t.max_cps} cps
                    </td>
                    <td className="mono">{rupeesFromSubpaise(t.cost_per_minute_subpaise)}</td>
                    <td className="mono">{t.priority}</td>
                    <td>
                      <Badge
                        tone={
                          t.health_status === "HEALTHY"
                            ? "ok"
                            : t.health_status === "DEGRADED"
                              ? "warn"
                              : "bad"
                        }
                      >
                        {t.health_status}
                      </Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}

      <section className="section">
        <div className="section-head">
          <h2>Add / Assign DID Number</h2>
        </div>
        <form className="filters" action={saveDidAction}>
          <div className="field">
            <label htmlFor="e164">E.164 Number</label>
            <input id="e164" name="e164_number" className="input mono" placeholder="+914041234567" required />
          </div>
          <div className="field">
            <label htmlFor="num_type">Type</label>
            <select id="num_type" name="number_type" className="select">
              <option value="DEDICATED_CITY_DID">DEDICATED_CITY_DID</option>
              <option value="TRAI_1600_TRANSACTIONAL">TRAI_1600_TRANSACTIONAL</option>
              <option value="TRAI_140_PROMOTIONAL">TRAI_140_PROMOTIONAL</option>
              <option value="SHARED_INGRESS_DID">SHARED_INGRESS_DID</option>
            </select>
          </div>
          <div className="field">
            <label htmlFor="circle">Circle</label>
            <input id="circle" name="telecom_circle" className="input" defaultValue="Telangana" required />
          </div>
          <div className="field">
            <label htmlFor="did_prov">Carrier</label>
            <input id="did_prov" name="provider" className="input mono" defaultValue="PLIVO" required />
          </div>
          <div className="field">
            <label htmlFor="trunk_uri">SIP Trunk URI</label>
            <input id="trunk_uri" name="sip_trunk_uri" className="input mono" defaultValue="sip:plivo-mum" required />
          </div>
          <div className="field">
            <label htmlFor="rental">Monthly Rental (Paise)</label>
            <input
              id="rental"
              name="monthly_rental_cost_paise"
              type="number"
              defaultValue={25000}
              className="input mono"
            />
          </div>
          <div className="field">
            <label htmlFor="assign_t">Assign Tenant</label>
            <select id="assign_t" name="assigned_tenant_id" className="select">
              <option value="">Unassigned Pool</option>
              {(tenantsRes.data ?? []).map((t) => (
                <option key={t.tenant_id} value={t.tenant_id}>
                  {t.spoken_brand_name}
                </option>
              ))}
            </select>
          </div>
          <div className="field" style={{ justifyContent: "flex-end" }}>
            <button className="btn btn-primary" type="submit">
              Save DID
            </button>
          </div>
        </form>
      </section>

      {numbersRes.error ? <Problem error={numbersRes.error} /> : null}
      {numbersRes.data ? (
        <section className="section">
          <div className="section-head">
            <h2>DID &amp; Virtual Number Stock</h2>
            <form action={seedPoolAction}>
              <button className="btn" type="submit">
                Seed Default Regional DID Pool
              </button>
            </form>
          </div>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>Number</th>
                  <th>Type</th>
                  <th>Circle / Provider</th>
                  <th>Monthly Cost</th>
                  <th>Assigned Business</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {numbersRes.data.map((n) => (
                  <tr key={n.number_id}>
                    <td className="mono">{n.e164_number}</td>
                    <td>{n.number_type}</td>
                    <td>
                      {n.telecom_circle} • {n.provider}
                    </td>
                    <td className="mono">{rupees(n.monthly_rental_cost_paise)}</td>
                    <td>{n.assigned_tenant_name ?? <span className="faint">unassigned</span>}</td>
                    <td>
                      <Badge tone={n.status === "ACTIVE" ? "ok" : "warn"}>{n.status}</Badge>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      ) : null}
    </>
  );
}
