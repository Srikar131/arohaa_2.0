import {
  ArrowRight,
  BookOpenText,
  ChatCircleDots,
  CheckCircle,
  Funnel,
  Phone,
  Play,
  SimCard,
  UserPlus,
  UsersThree,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";

import { CallRow } from "@/components/call-row";
import { VolumeChart } from "@/components/volume-chart";
import { EmptyState, ErrorNotice, PageHeader, Panel, Stat, StatusPill, tryLoad } from "@/components/portal-ui";
import {
  getKnowledgeReadiness,
  getMe,
  getRoiReport,
  getTelephonyOverview,
  listAgents,
  listCalls,
  listCampaigns,
  listEscalations,
} from "@/lib/customer-api";
import {
  formatDuration,
  formatPhone,
  formatRelativeIST,
  formatRupeesFromPaise,
  greetingIST,
  languageName,
} from "@/lib/format";

export const dynamic = "force-dynamic";

type StepState = "done" | "current" | "todo";

export default async function CustomerHomePage() {
  const [meRes, roiRes, agentsRes, telephonyRes, escRes, callsRes, readinessRes, campaignsRes] = await Promise.all([
    tryLoad(() => getMe()),
    tryLoad(() => getRoiReport(30)),
    tryLoad(() => listAgents()),
    tryLoad(() => getTelephonyOverview()),
    tryLoad(() => listEscalations()),
    tryLoad(() => listCalls(undefined, 6)),
    tryLoad(() => getKnowledgeReadiness()),
    tryLoad(() => listCampaigns()),
  ]);

  const me = meRes.data;
  const roi = roiRes.data;
  const agents = agentsRes.data ?? [];
  const liveAgents = agents.filter((a) => a.is_active);
  const agentName = new Map(agents.map((a) => [a.agent_id, a.persona_name]));
  const firstAgent = liveAgents[0] ?? agents[0];

  const telephony = telephonyRes.data;
  const assignedNumbers = telephony?.assigned_numbers ?? [];
  const forwardingOn = Boolean(telephony?.forwarding?.carrier_operator);
  const byocLive = (telephony?.byoc_trunks ?? []).filter((t) => t.is_active).length;
  const hasNumber = assignedNumbers.length > 0 || forwardingOn || byocLive > 0;
  const isVerified = me?.kyc_status === "VERIFIED";

  const pending = (escRes.data ?? []).filter((e) => e.status === "PENDING");
  const calls = callsRes.data ?? [];
  const totalCalls = roi?.kpis.total_calls ?? 0;
  const hasCalled = totalCalls > 0 || calls.length > 0;

  const readiness = readinessRes.data;
  const knowledgeReady = readiness?.ready ?? me?.active_fact_version != null;
  const runningCampaigns = (campaignsRes.data ?? []).filter((c) => c.status === "RUNNING").length;

  const balance = me?.wallet_balance_paise ?? roi?.wallet_balance_paise ?? 0;
  const rate = me?.plan.rate_per_minute_paise || 600;
  const minutesLeft = Math.floor(balance / rate);

  const testHref = firstAgent ? `/portal/agents/${firstAgent.agent_id}?tab=test` : "/portal/playground";

  const stepsDone = [agents.length > 0, knowledgeReady, hasCalled, hasNumber && isVerified];
  const firstOpen = stepsDone.findIndex((done) => !done);
  const stepState = (index: number): StepState =>
    stepsDone[index] ? "done" : index === firstOpen ? "current" : "todo";
  const allLive = firstOpen === -1;

  const firstName = (me?.user.full_name ?? "").trim().split(/\s+/)[0];
  const greeting = `${greetingIST()}${firstName ? `, ${firstName}` : ""}`;
  const today = new Date().toLocaleDateString("en-IN", {
    weekday: "long",
    day: "numeric",
    month: "long",
    timeZone: "Asia/Kolkata",
  });

  let status: string;
  if (agents.length === 0) {
    status = "Hire your first AI employee and it can start practising calls on your starter credits today.";
  } else if (!hasNumber) {
    status = `${firstAgent?.persona_name ?? "Your employee"} is ready to practise. Connect a number when you want real callers to get through.`;
  } else {
    const [onlyLive, ...otherLive] = liveAgents;
    const liveText = !onlyLive
      ? agents.length === 1
        ? `${firstAgent?.persona_name ?? "Your employee"} is paused`
        : "All your employees are paused"
      : otherLive.length === 0
        ? `${onlyLive.persona_name} is live`
        : `${liveAgents.length} employees are live`;
    status =
      pending.length > 0
        ? `${liveText}. ${pending.length} ${pending.length === 1 ? "question is" : "questions are"} waiting for your answer.`
        : `${liveText}. Nothing is waiting for you right now.`;
  }

  return (
    <>
      <PageHeader eyebrow={today} title={greeting} subtitle={status}>
        <Link className="btn" href="/portal/onboarding">
          <UserPlus size={16} aria-hidden />
          Hire an employee
        </Link>
        {firstAgent ? (
          <Link className="btn btn-primary" href={testHref}>
            <Play size={15} weight="fill" aria-hidden />
            Test call
          </Link>
        ) : null}
      </PageHeader>

      {roiRes.error ? <ErrorNotice error={roiRes.error} /> : null}

      <div className="stack-lg">
        {!allLive ? (
          <Panel
            title="Go live in four steps"
            sub={`${stepsDone.filter(Boolean).length} of 4 done. Starter credits cover your practice calls.`}
            flush
          >
            <ol className="steps" style={{ listStyle: "none", margin: 0, padding: 0 }}>
              <li className="step" data-state={stepState(0)}>
                <span className="step-index">{stepsDone[0] ? <CheckCircle size={14} weight="bold" /> : 1}</span>
                <span className="step-title">Hire an AI employee</span>
                <span className="step-text">
                  {agents.length > 0
                    ? `${agents.length} hired, ${liveAgents.length} live.`
                    : "Pick a job: answer calls, call new leads, or run a campaign."}
                </span>
                {stepState(0) === "current" ? (
                  <Link className="btn btn-primary btn-sm" href="/portal/onboarding">
                    Hire now <ArrowRight size={14} aria-hidden />
                  </Link>
                ) : null}
              </li>
              <li className="step" data-state={stepState(1)}>
                <span className="step-index">{stepsDone[1] ? <CheckCircle size={14} weight="bold" /> : 2}</span>
                <span className="step-title">Check what it knows</span>
                <span className="step-text">
                  {readiness
                    ? knowledgeReady
                      ? `Business knowledge is ${readiness.score_pct}% complete.`
                      : `${readiness.score_pct}% complete. ${readiness.missing_required.length} required ${readiness.missing_required.length === 1 ? "item" : "items"} missing.`
                    : "Prices, timings and policies it may quote."}
                </span>
                {stepState(1) === "current" ? (
                  <Link className="btn btn-primary btn-sm" href="/portal/knowledge">
                    Review knowledge <ArrowRight size={14} aria-hidden />
                  </Link>
                ) : null}
              </li>
              <li className="step" data-state={stepState(2)}>
                <span className="step-index">{stepsDone[2] ? <CheckCircle size={14} weight="bold" /> : 3}</span>
                <span className="step-title">Hear it on a test call</span>
                <span className="step-text">
                  {hasCalled
                    ? `${totalCalls} ${totalCalls === 1 ? "call" : "calls"} in the last 30 days.`
                    : "Talk to it in your browser, or let it ring your own mobile."}
                </span>
                {stepState(2) === "current" ? (
                  <Link className="btn btn-primary btn-sm" href={testHref}>
                    Start a test <ArrowRight size={14} aria-hidden />
                  </Link>
                ) : null}
              </li>
              <li className="step" data-state={stepState(3)}>
                <span className="step-index">{stepsDone[3] ? <CheckCircle size={14} weight="bold" /> : 4}</span>
                <span className="step-title">Go live on a number</span>
                <span className="step-text">
                  {hasNumber ? "Number connected." : "Claim an Indian number or forward your own."}{" "}
                  {isVerified ? "Business verified." : me?.kyc_submitted ? "Verification in review." : "Verify your business."}
                </span>
                {stepState(3) === "current" ? (
                  <Link className="btn btn-primary btn-sm" href="/portal/numbers?tab=buy">
                    Connect a number <ArrowRight size={14} aria-hidden />
                  </Link>
                ) : null}
              </li>
            </ol>
          </Panel>
        ) : null}

        <Panel
          title="How your workspace connects"
          sub="Knowledge feeds your employees, channels bring them calls, and every call ends in an outcome."
          flush
        >
          <div className="map">
            <Link className="map-node" href="/portal/knowledge">
              <span className="map-node-head">
                <BookOpenText size={16} aria-hidden /> Business knowledge
              </span>
              <span className="map-node-value">{readiness ? `${readiness.score_pct}%` : me?.active_fact_version ? `v${me.active_fact_version}` : "Empty"}</span>
              <span className="map-node-meta">
                {readiness
                  ? `${readiness.counts.services} services · ${readiness.counts.policies} policies`
                  : "Verified facts your employees may say"}
              </span>
              <span className="map-node-state">
                {knowledgeReady ? (
                  <StatusPill status="ACTIVE" label="Ready" />
                ) : (
                  <StatusPill status="PENDING" label="Needs details" />
                )}
              </span>
            </Link>

            <Link className="map-node" href="/portal/agents">
              <span className="map-node-head">
                <UsersThree size={16} aria-hidden /> AI employees
              </span>
              <span className="map-node-value">
                {liveAgents.length}
                <span className="muted" style={{ fontSize: 15, fontWeight: 500 }}> of {agents.length} live</span>
              </span>
              <span className="map-node-meta truncate">
                {agents.length > 0 ? agents.slice(0, 3).map((a) => a.persona_name).join(", ") : "No one hired yet"}
              </span>
              <span className="map-node-state">
                {liveAgents.length > 0 ? (
                  <StatusPill status="ACTIVE" label="Working" />
                ) : (
                  <StatusPill status="PENDING" label={agents.length > 0 ? "All paused" : "Hire one"} />
                )}
              </span>
            </Link>

            <Link className="map-node" href="/portal/numbers">
              <span className="map-node-head">
                <SimCard size={16} aria-hidden /> Channels
              </span>
              <span className="map-node-value">
                {assignedNumbers.length + byocLive}
                <span className="muted" style={{ fontSize: 15, fontWeight: 500 }}>
                  {" "}
                  {assignedNumbers.length + byocLive === 1 ? "number" : "numbers"}
                </span>
              </span>
              <span className="map-node-meta">
                Forwarding {forwardingOn ? (telephony?.forwarding.forwarding_verified ? "verified" : "set up") : "off"} ·{" "}
                {runningCampaigns} {runningCampaigns === 1 ? "campaign" : "campaigns"} running
              </span>
              <span className="map-node-state">
                {hasNumber ? (
                  <StatusPill status="ACTIVE" label="Reachable" />
                ) : (
                  <StatusPill status="PENDING" label="Practice only" />
                )}
              </span>
            </Link>

            <Link className="map-node" href="/portal/calls">
              <span className="map-node-head">
                <Phone size={16} aria-hidden /> Conversations
              </span>
              <span className="map-node-value">{totalCalls}</span>
              <span className="map-node-meta">
                {roi && totalCalls > 0
                  ? `${roi.kpis.answer_rate_pct}% answered · avg ${formatDuration(roi.kpis.avg_duration_seconds)}`
                  : "Last 30 days"}
              </span>
              <span className="map-node-state">
                {totalCalls > 0 ? (
                  <StatusPill status="ACTIVE" label={`${roi?.kpis.resolved_calls ?? 0} resolved`} />
                ) : (
                  <StatusPill status="NONE" label="No calls yet" />
                )}
              </span>
            </Link>

            <Link className="map-node" href="/portal/leads">
              <span className="map-node-head">
                <Funnel size={16} aria-hidden /> Outcomes
              </span>
              <span className="map-node-value">
                {roi?.kpis.converted_outcomes ?? 0}
                <span className="muted" style={{ fontSize: 15, fontWeight: 500 }}> qualified</span>
              </span>
              <span className="map-node-meta">
                {roi ? `${roi.kpis.missed_recovered_calls} missed calls rescued` : "Qualified and booked leads"}
              </span>
              <span className="map-node-state">
                {pending.length > 0 ? (
                  <StatusPill status="PENDING" label={`${pending.length} need you`} />
                ) : (
                  <StatusPill status="NONE" label="Nothing waiting" />
                )}
              </span>
            </Link>
          </div>
        </Panel>

        <div className="grid-main-aside">
          <div className="stack">
            <Panel
              title="Last 30 days"
              sub="Grey bars are all calls. The turmeric part was resolved without you."
              actions={
                <Link className="btn btn-ghost btn-sm" href="/portal/performance">
                  Full report <ArrowRight size={14} aria-hidden />
                </Link>
              }
            >
              {roi ? (
                <div className="stack">
                  <VolumeChart report={roi} />
                  <div className="legend">
                    <span>
                      <i /> All calls
                    </span>
                    <span>
                      <i data-series="part" /> Resolved by your employees
                    </span>
                  </div>
                </div>
              ) : (
                <EmptyState title="No report yet" detail="Numbers appear here after your first call." />
              )}
            </Panel>

            {roi ? (
              <div className="stat-strip">
                <Stat label="Spend" value={formatRupeesFromPaise(roi.kpis.total_spend_paise)} meta="Last 30 days" />
                <Stat
                  label="Cost per outcome"
                  value={roi.kpis.converted_outcomes > 0 ? formatRupeesFromPaise(roi.kpis.cost_per_conversion_paise) : "None yet"}
                  meta={`${roi.kpis.converted_outcomes} qualified or booked`}
                />
                <Stat
                  label="Guesses refused"
                  value={roi.kpis.zero_guess_intercepts}
                  meta="Unverified claims it would not make"
                />
              </div>
            ) : null}

            <Panel
              title="Latest conversations"
              actions={
                <Link className="btn btn-ghost btn-sm" href="/portal/calls">
                  All conversations <ArrowRight size={14} aria-hidden />
                </Link>
              }
              flush
            >
              {callsRes.error ? (
                <div className="panel-body">
                  <ErrorNotice error={callsRes.error} />
                </div>
              ) : calls.length === 0 ? (
                <EmptyState
                  icon={<Phone size={20} />}
                  title="No conversations yet"
                  detail="Every call your employees take or make shows up here with its transcript, recording and outcome."
                  action={
                    <Link className="btn btn-sm" href={testHref}>
                      <Play size={14} weight="fill" aria-hidden /> Place a test call
                    </Link>
                  }
                />
              ) : (
                <div className="list">
                  {calls.map((c) => (
                    <CallRow key={c.call_id} call={c} employee={c.agent_id ? agentName.get(c.agent_id) : null} />
                  ))}
                </div>
              )}
            </Panel>
          </div>

          <div className="stack">
            <Panel
              title="Needs you"
              icon={<ChatCircleDots size={16} weight="fill" aria-hidden />}
              sub="Questions your employees would not guess. Your answer can become a verified fact."
              actions={
                pending.length > 0 ? (
                  <Link className="btn btn-sm" href="/portal/escalations">
                    Answer
                  </Link>
                ) : null
              }
              flush
            >
              {pending.length === 0 ? (
                <EmptyState
                  title="Nothing waiting"
                  detail={
                    hasCalled
                      ? "Every question so far was answered from verified facts."
                      : "When a caller asks something your facts do not cover, the question lands here instead of being guessed."
                  }
                />
              ) : (
                <div className="list">
                  {pending.slice(0, 4).map((esc) => (
                    <Link key={esc.escalation_id} className="list-row" href="/portal/escalations">
                      <span className="list-row-main">
                        <span className="list-row-title" style={{ whiteSpace: "normal" }}>
                          {esc.unverified_question_summary ?? "A caller asked something your facts do not cover."}
                        </span>
                        <span className="list-row-sub">
                          {formatPhone(esc.caller_phone)} · {languageName(esc.caller_language)} ·{" "}
                          {formatRelativeIST(esc.created_at)}
                        </span>
                      </span>
                    </Link>
                  ))}
                </div>
              )}
            </Panel>

            <Panel
              title="Credits"
              actions={
                <Link className="btn btn-sm" href="/portal/billing">
                  Add credits
                </Link>
              }
            >
              <div className="stack-sm">
                <div className={`stat-value${minutesLeft < 10 ? " text-warn" : ""}`}>
                  {formatRupeesFromPaise(balance)}
                </div>
                <p className="muted" style={{ fontSize: 13 }}>
                  About {minutesLeft} minutes of calls at {formatRupeesFromPaise(rate)} a minute, billed every 30
                  seconds.
                </p>
              </div>
            </Panel>
          </div>
        </div>
      </div>
    </>
  );
}
