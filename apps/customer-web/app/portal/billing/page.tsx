import {
  Browser,
  CheckCircle,
  Coins,
  PhoneX,
  Receipt,
  Stack,
  Timer,
  WarningCircle,
} from "@phosphor-icons/react/dist/ssr";
import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import {
  EmptyState,
  ErrorNotice,
  PageHeader,
  Panel,
  tryLoad,
} from "@/components/portal-ui";
import { createTopupOrder, getBillingSummary } from "@/lib/customer-api";
import {
  type BadgeTone,
  formatRupeesFromPaise,
  humanizeStatus,
  relativeLower,
} from "@/lib/format";

export const dynamic = "force-dynamic";

const PRESETS = [500, 1000, 2500, 5000];

const BILLING_MODE: Record<string, string> = {
  PREPAID_WALLET: "Pay as you go, from prepaid credits",
  POSTPAID: "Monthly bill",
  POSTPAID_INVOICE: "Monthly bill",
};

const PURPOSE: Record<string, string> = {
  WALLET_TOPUP: "Credit top-up",
  AUTO_RECHARGE: "Automatic top-up",
  INVOICE_SETTLEMENT: "Invoice payment",
};

const PAYMENT_STATUS: Record<string, { label: string; tone?: BadgeTone }> = {
  CREATED: { label: "Waiting for payment", tone: "warn" },
  AUTHORIZED: { label: "Being confirmed", tone: "warn" },
  CAPTURED: { label: "Paid", tone: "ok" },
  FAILED: { label: "Failed", tone: "bad" },
  REFUNDED: { label: "Refunded" },
};

const INVOICE_STATUS: Record<string, { label: string; tone?: BadgeTone }> = {
  DRAFT: { label: "Being prepared", tone: "warn" },
  ISSUED: { label: "Issued", tone: "ok" },
  CANCELLED: { label: "Cancelled" },
};

function formatDay(date: string) {
  const d = new Date(date);
  if (Number.isNaN(d.getTime())) return date;
  return d.toLocaleDateString("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

async function topupAction(form: FormData) {
  "use server";
  const custom = String(form.get("custom_rupees") ?? "").trim();
  const rupees = Number(custom || form.get("rupees"));
  if (!Number.isFinite(rupees) || rupees < 100) {
    redirect(
      `/portal/billing?error=${encodeURIComponent("The smallest top-up is ₹100.")}`,
    );
  }
  const amountPaise = Math.round(rupees) * 100;
  let orderId = "";
  let errMsg = "We could not start the top-up. Try again.";
  try {
    const order = await createTopupOrder(amountPaise);
    orderId = order.order_id;
  } catch (err) {
    errMsg = err instanceof Error && err.message ? err.message : errMsg;
  }
  if (!orderId) {
    redirect(`/portal/billing?error=${encodeURIComponent(errMsg)}`);
  }
  revalidatePath("/portal/billing");
  redirect(
    `/portal/billing?order=${encodeURIComponent(orderId)}&amount=${amountPaise}`,
  );
}

export default async function CustomerBillingPage({
  searchParams,
}: {
  searchParams: Promise<{ error?: string; order?: string; amount?: string }>;
}) {
  const { error, order, amount } = await searchParams;
  const loaded = await tryLoad(() => getBillingSummary());
  const data = loaded.data;
  const account = data?.account ?? null;
  const rate = account?.rate_per_minute_paise ?? 0;
  const minutesLeft =
    data && rate > 0 ? Math.floor(data.wallet_balance_paise / rate) : null;
  const low = minutesLeft !== null && minutesLeft < 10;
  const minutesFor = (rupees: number) =>
    rate > 0 ? Math.floor((rupees * 100) / rate) : null;

  const history = data
    ? [
        ...data.recent_payments.map((p) => ({
          id: p.payment_id,
          when: p.created_at,
          title: PURPOSE[p.purpose] ?? humanizeStatus(p.purpose),
          sub: `${relativeLower(p.created_at)} · ${p.provider_order_id ?? `ref ${p.payment_id.slice(0, 8)}`}`,
          amount: p.amount_paise,
          status: PAYMENT_STATUS[p.status] ?? {
            label: humanizeStatus(p.status),
          },
        })),
        ...data.gst_invoices.map((inv) => ({
          id: inv.invoice_id,
          when: `${inv.period_end}T23:59:59+05:30`,
          title: `GST invoice ${inv.invoice_number}`,
          sub: `${formatDay(inv.period_start)} to ${formatDay(inv.period_end)}`,
          amount: inv.total_paise,
          status: INVOICE_STATUS[inv.status] ?? {
            label: humanizeStatus(inv.status),
          },
        })),
      ].sort((a, b) => (a.when < b.when ? 1 : -1))
    : [];

  return (
    <>
      <PageHeader
        title="Credits and billing"
        subtitle="You pay only for connected talk time, counted in 30 second steps. Credits never expire."
      />

      {error ? (
        <p className="notice" data-tone="bad" role="alert">
          <WarningCircle size={18} weight="fill" aria-hidden />
          <span>{error}</span>
        </p>
      ) : null}
      {order ? (
        <p className="notice" data-tone="ok">
          <CheckCircle size={18} weight="fill" aria-hidden />
          <span>
            Top-up order
            {amount && Number(amount) > 0
              ? ` for ${formatRupeesFromPaise(Number(amount))}`
              : ""}{" "}
            created (reference <span className="mono">{order}</span>). Your
            balance goes up as soon as Razorpay confirms the payment.
          </span>
        </p>
      ) : null}

      {loaded.error ? <ErrorNotice error={loaded.error} /> : null}

      {data ? (
        <div className="stack">
          <section
            className="panel balance"
            data-tone={low ? "warn" : undefined}
          >
            <div className="balance-main">
              <span className="stat-label">
                <Coins size={14} aria-hidden /> Credit balance
              </span>
              <span className="balance-value tabular">
                {formatRupeesFromPaise(data.wallet_balance_paise)}
              </span>
              <span className="muted" style={{ fontSize: 13.5 }}>
                {minutesLeft === null
                  ? "Your rate is not set yet."
                  : minutesLeft === 0
                    ? "Less than a minute of talk time left. Add credits so calls are not cut short."
                    : `About ${minutesLeft} ${minutesLeft === 1 ? "minute" : "minutes"} of talk time at your rate.`}
              </span>
              {low ? (
                <span
                  className="badge"
                  data-tone="warn"
                  style={{ justifySelf: "start" }}
                >
                  Running low
                </span>
              ) : null}
            </div>
            <dl className="kv balance-facts">
              <dt>Your rate</dt>
              <dd className="tabular">
                {account
                  ? `${formatRupeesFromPaise(account.rate_per_minute_paise)} a minute, ${formatRupeesFromPaise(
                      account.pulse_cost_paise,
                    )} per 30 seconds`
                  : "Not set"}
              </dd>
              <dt>How you pay</dt>
              <dd>
                {account
                  ? (BILLING_MODE[account.billing_mode] ??
                    humanizeStatus(account.billing_mode))
                  : "Not set"}
              </dd>
              <dt>Automatic top-up</dt>
              <dd>{account?.auto_recharge_enabled ? "On" : "Off"}</dd>
              <dt>GSTIN</dt>
              <dd className="tabular">{account?.gstin ?? "Not added"}</dd>
            </dl>
          </section>

          <div className="grid-main-aside">
            <div className="stack">
              <Panel
                title="Add credits"
                icon={<Coins size={16} aria-hidden />}
                sub="Pick an amount. Credits are added when Razorpay confirms the payment."
              >
                <form action={topupAction} className="stack">
                  <fieldset>
                    <legend className="visually-hidden">Amount</legend>
                    <div
                      className="choice-grid"
                      style={{
                        gridTemplateColumns:
                          "repeat(auto-fit, minmax(120px, 1fr))",
                      }}
                    >
                      {PRESETS.map((r) => {
                        const mins = minutesFor(r);
                        return (
                          <label key={r} className="choice">
                            <input
                              type="radio"
                              name="rupees"
                              value={r}
                              defaultChecked={r === 1000}
                            />
                            <strong
                              className="tabular"
                              style={{ fontSize: 16 }}
                            >
                              ₹{r.toLocaleString("en-IN")}
                            </strong>
                            <span className="muted" style={{ fontSize: 12.5 }}>
                              {mins !== null ? `About ${mins} min` : "Credits"}
                            </span>
                          </label>
                        );
                      })}
                    </div>
                  </fieldset>
                  <div className="cluster" style={{ alignItems: "end" }}>
                    <label className="field" style={{ width: 220 }}>
                      <span>Or type an amount in rupees</span>
                      <input
                        className="input tabular"
                        name="custom_rupees"
                        type="number"
                        min={100}
                        step={1}
                        inputMode="numeric"
                        placeholder="1500"
                      />
                    </label>
                    <button className="btn btn-primary" type="submit">
                      Top up
                    </button>
                  </div>
                  <span className="field-hint">
                    The smallest top-up is ₹100.
                  </span>
                </form>
              </Panel>

              <Panel
                title="Payments and invoices"
                icon={<Receipt size={16} aria-hidden />}
                flush
              >
                {history.length === 0 ? (
                  <EmptyState
                    icon={<Receipt size={20} />}
                    title="Nothing here yet"
                    detail="Top-ups and monthly GST invoices appear here as they happen."
                  />
                ) : (
                  <div className="list">
                    {history.map((h) => (
                      <div key={h.id} className="list-row">
                        <span className="list-row-main">
                          <span className="list-row-title">{h.title}</span>
                          <span className="list-row-sub">{h.sub}</span>
                        </span>
                        <span
                          className="tabular"
                          style={{ fontSize: 13.5, fontWeight: 550 }}
                        >
                          {formatRupeesFromPaise(h.amount)}
                        </span>
                        <span className="badge" data-tone={h.status.tone}>
                          {h.status.label}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
            </div>

            <div className="stack">
              <Panel title="What you pay for" flush>
                <div className="list">
                  <div className="list-row">
                    <span className="glyph" aria-hidden>
                      <Timer size={16} />
                    </span>
                    <span className="list-row-main">
                      <span className="list-row-title">
                        Connected talk time only
                      </span>
                      <span className="muted" style={{ fontSize: 12.5 }}>
                        {account
                          ? `${formatRupeesFromPaise(account.rate_per_minute_paise)} a minute, counted in 30 second steps of ${formatRupeesFromPaise(account.pulse_cost_paise)}.`
                          : "Counted in 30 second steps once a call connects."}
                      </span>
                    </span>
                  </div>
                  <div className="list-row">
                    <span className="glyph" aria-hidden>
                      <PhoneX size={16} />
                    </span>
                    <span className="list-row-main">
                      <span className="list-row-title">
                        Unanswered calls are free
                      </span>
                      <span className="muted" style={{ fontSize: 12.5 }}>
                        Ringing, busy and switched-off numbers cost nothing.
                      </span>
                    </span>
                  </div>
                  <div className="list-row">
                    <span className="glyph" aria-hidden>
                      <Browser size={16} />
                    </span>
                    <span className="list-row-main">
                      <span className="list-row-title">
                        Browser tests are free
                      </span>
                      <span className="muted" style={{ fontSize: 12.5 }}>
                        Practise in the browser as often as you like. Test calls
                        to a real phone use credits.
                      </span>
                    </span>
                  </div>
                </div>
              </Panel>

              <Panel title="Plans" icon={<Stack size={16} aria-hidden />} flush>
                {data.available_plans.length === 0 ? (
                  <p
                    className="muted"
                    style={{ margin: 0, padding: "14px 18px", fontSize: 13.5 }}
                  >
                    No other plans are offered right now.
                  </p>
                ) : (
                  <div className="list">
                    {data.available_plans.map((p) => (
                      <div
                        key={p.plan_id}
                        className="list-row"
                        style={{ alignItems: "start" }}
                      >
                        <span className="list-row-main">
                          <span className="list-row-title">
                            {p.display_name}
                          </span>
                          <span
                            className="list-row-sub"
                            style={{ whiteSpace: "normal" }}
                          >
                            {[
                              BILLING_MODE[p.billing_mode] ??
                                humanizeStatus(p.billing_mode),
                              p.included_minutes > 0
                                ? `${p.included_minutes} min included`
                                : null,
                              `${p.max_concurrent_calls} calls at once`,
                              `${p.max_agents} ${p.max_agents === 1 ? "employee" : "employees"}`,
                            ]
                              .filter(Boolean)
                              .join(" · ")}
                          </span>
                        </span>
                        <span
                          style={{ textAlign: "right", fontSize: 12.5 }}
                          className="tabular"
                        >
                          <strong style={{ fontSize: 13.5 }}>
                            {formatRupeesFromPaise(p.rate_per_minute_paise)}
                          </strong>
                          <span className="muted"> a min</span>
                          {p.monthly_base_fee_paise > 0 ? (
                            <span
                              className="muted"
                              style={{ display: "block" }}
                            >
                              +{" "}
                              {formatRupeesFromPaise(p.monthly_base_fee_paise)}{" "}
                              a month
                            </span>
                          ) : null}
                        </span>
                      </div>
                    ))}
                  </div>
                )}
              </Panel>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
