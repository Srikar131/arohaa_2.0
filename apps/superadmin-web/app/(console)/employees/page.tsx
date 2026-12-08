import type { Metadata } from "next";
import Link from "next/link";

import { attempt, Badge, Empty, Metric, PageHead, Problem } from "@/components/ui";
import { getEmployees, getLabOptions } from "@/lib/backend";
import {
  languagesOf,
  roleDirection,
  roleLabel,
  testBlocker,
  testHref,
  voiceOf,
  workOf,
} from "@/lib/employees";
import { dateTime, duration, waitTone } from "@/lib/format";

export const metadata: Metadata = { title: "AI employees" };
export const dynamic = "force-dynamic";

export default async function EmployeesPage() {
  const [employees, options] = await Promise.all([attempt(getEmployees), attempt(getLabOptions)]);
  const rows = employees.data ?? [];
  // Without the worker's voice list, voices show by their ids.
  const engines = options.data?.tts_engines ?? [];
  const active = rows.filter((row) => row.is_active).length;
  const businesses = new Set(rows.map((row) => row.tenant_id)).size;
  const calls = rows.reduce((sum, row) => sum + row.calls_30d, 0);
  const blocked = rows.filter((row) => testBlocker(row) !== null).length;

  return (
    <>
      <PageHead
        title="AI employees"
        lead="Every business's AI employees: the calls each one takes, the voice it speaks in and how its calls went. Test any of them in the Voice Lab, paused ones too, before they take real calls."
      />

      {employees.error ? <Problem error={employees.error} /> : null}
      {employees.data && rows.length === 0 ? (
        <Empty title="No AI employees yet" action={{ href: "/tenants", label: "Open Businesses" }}>
          A business creates its employees in its portal. You can also add one on the business&apos;s page.
        </Empty>
      ) : null}

      {rows.length > 0 ? (
        <>
          <dl className="metrics">
            <Metric
              label="AI employees"
              value={String(rows.length)}
              note={`${active} active, ${rows.length - active} paused`}
            />
            <Metric label="Businesses" value={String(businesses)} note="with at least one employee" />
            <Metric label="Calls, 30 days" value={String(calls)} note="taken by these employees" />
            <Metric
              label="Cannot test yet"
              value={String(blocked)}
              tone={blocked > 0 ? "warn" : "ok"}
              note={blocked > 0 ? "Their business has no saved facts" : "Every employee can be tested"}
            />
          </dl>

          <div className="table-wrap" style={{ marginTop: 22 }}>
            <table className="table">
              <thead>
                <tr>
                  <th>Employee</th>
                  <th>Business</th>
                  <th>Job</th>
                  <th>Voice</th>
                  <th>Takes</th>
                  <th className="num">Calls, 30 days</th>
                  <th className="num">Test</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((row) => {
                  const voice = voiceOf(row, engines);
                  const work = workOf(row);
                  const blocker = testBlocker(row);
                  return (
                    <tr key={row.agent_id}>
                      <td>
                        <div className="row" style={{ gap: 8 }}>
                          <strong>{row.persona_name}</strong>
                          <Badge tone={row.is_active ? "ok" : "neutral"}>{row.is_active ? "Active" : "Paused"}</Badge>
                        </div>
                        <div className="muted" style={{ fontSize: 12 }}>
                          {row.name}
                        </div>
                      </td>
                      <td>
                        <Link href={`/tenants/${row.tenant_id}`} className="link">
                          {row.tenant_name}
                        </Link>
                        <div className="mono faint" style={{ fontSize: 12 }}>
                          {row.tenant}
                        </div>
                      </td>
                      <td>
                        <div>{roleLabel(row.role)}</div>
                        <div className="muted" style={{ fontSize: 12 }}>
                          {roleDirection(row.role)} · {languagesOf(row)}
                        </div>
                      </td>
                      <td>
                        <div>{voice.name}</div>
                        {voice.engine ? (
                          <div className="muted" style={{ fontSize: 12 }}>
                            {voice.engine}
                          </div>
                        ) : null}
                      </td>
                      <td style={{ maxWidth: 260 }}>
                        {work.takes.length > 0 ? (
                          <div className="row" style={{ gap: 4, flexWrap: "wrap" }}>
                            {work.takes.map((take) => (
                              <Badge key={take} tone="accent">
                                {take}
                              </Badge>
                            ))}
                          </div>
                        ) : null}
                        {work.note ? (
                          <div className="muted" style={{ fontSize: 12, marginTop: work.takes.length > 0 ? 4 : 0 }}>
                            {work.note}
                          </div>
                        ) : null}
                      </td>
                      <td className="num">
                        <Link href={`/calls?tenant=${encodeURIComponent(row.tenant)}`} className="link">
                          {row.calls_30d}
                        </Link>
                        <div className="faint" style={{ fontSize: 11 }}>
                          {row.last_call_at ? `last ${dateTime(row.last_call_at)}` : "no calls yet"}
                        </div>
                        {row.reply_ms_30d !== null ? (
                          <div style={{ marginTop: 4 }}>
                            <Badge tone={waitTone(row.reply_ms_30d)}>replies in {duration(row.reply_ms_30d)}</Badge>
                          </div>
                        ) : null}
                      </td>
                      <td className="num">
                        <div className="row" style={{ justifyContent: "flex-end", gap: 6 }}>
                          {blocker ? (
                            <button className="btn btn-small" type="button" disabled title={blocker}>
                              Test
                            </button>
                          ) : (
                            <Link
                              className="btn btn-small btn-primary"
                              href={testHref(row)}
                              aria-label={`Test ${row.persona_name} of ${row.tenant_name}`}
                            >
                              Test
                            </Link>
                          )}
                          <Link
                            className="btn btn-small btn-quiet"
                            href={`/tenants/${row.tenant_id}#employees`}
                            aria-label={`Change ${row.persona_name} on ${row.tenant_name}'s page`}
                          >
                            Change
                          </Link>
                        </div>
                        {blocker ? (
                          <div className="faint" style={{ fontSize: 11, marginTop: 4, maxWidth: 180, marginLeft: "auto" }}>
                            {blocker}
                          </div>
                        ) : null}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <p className="faint" style={{ fontSize: 12, marginTop: 12, maxWidth: "80ch" }}>
            A call goes to the employee its line, the forwarding or its campaign names. One that names
            nobody, or names a paused employee, goes to the business&apos;s default: the most recently changed
            active employee, a receptionist first for incoming calls. Test opens the Voice Lab with the
            employee chosen, for a browser call, a call to the owner&apos;s phone, or a chat. A test runs a
            paused employee as well.
          </p>
        </>
      ) : null}
    </>
  );
}
