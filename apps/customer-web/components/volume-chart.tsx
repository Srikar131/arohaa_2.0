import type { RoiReport } from "@/lib/customer-api";

/** The last `count` calendar days in India, oldest first, as YYYY-MM-DD. */
export function lastDaysIST(count: number, now = new Date()): string[] {
  const days: string[] = [];
  for (let i = count - 1; i >= 0; i -= 1) {
    days.push(new Date(now.getTime() - i * 86_400_000).toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }));
  }
  return days;
}

export function shortDay(isoDay: string) {
  const dt = new Date(`${isoDay}T12:00:00+05:30`);
  return dt.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
}

/** Daily calls as bars, with the resolved share filled in. Days without calls still get a slot. */
export function VolumeChart({ report }: { report: RoiReport }) {
  const days = lastDaysIST(report.window_days || 30);
  const firstDay = days[0];
  const byDay = new Map(report.daily_series.map((row) => [row.day.slice(0, 10), row]));
  const rows = days.map((day) => ({ day, calls: byDay.get(day)?.calls ?? 0, resolved: byDay.get(day)?.resolved ?? 0 }));
  const peak = Math.max(1, ...rows.map((r) => r.calls));
  const total = rows.reduce((sum, r) => sum + r.calls, 0);
  const resolved = rows.reduce((sum, r) => sum + r.resolved, 0);

  return (
    <div style={{ position: "relative" }}>
      {total === 0 ? (
        <p
          className="muted"
          style={{ position: "absolute", inset: "0 0 24px", display: "grid", placeItems: "center", fontSize: 13 }}
        >
          No calls in the last {days.length} days yet.
        </p>
      ) : null}
      <div
        className="bars"
        role="img"
        aria-label={`${total} calls in the last ${days.length} days, ${resolved} resolved without you.`}
        style={{ opacity: total === 0 ? 0.55 : 1 }}
      >
        {rows.map((r) => (
          <div
            key={r.day}
            className="bar"
            title={`${shortDay(r.day)}: ${r.calls} calls, ${r.resolved} resolved`}
          >
            <div className="bar-total" style={{ height: `${(r.calls / peak) * 100}%`, minHeight: r.calls ? 3 : 1 }}>
              <div className="bar-part" style={{ height: r.calls ? `${(r.resolved / r.calls) * 100}%` : 0 }} />
            </div>
          </div>
        ))}
      </div>
      <div className="bars-axis">
        <span>{firstDay ? shortDay(firstDay) : null}</span>
        <span>Today</span>
      </div>
    </div>
  );
}

