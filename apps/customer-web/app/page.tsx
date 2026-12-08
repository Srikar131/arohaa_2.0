import {
  ArrowRight,
  BookOpenText,
  ChatCircleText,
  CheckCircle,
  CurrencyInr,
  Headset,
  Lightning,
  Megaphone,
  Phone,
  PhoneIncoming,
  Play,
  Question,
  UserCircle,
  UserPlus,
} from "@phosphor-icons/react/dist/ssr";
import Link from "next/link";
import type { CSSProperties } from "react";

import { ArohhaLogo, ArohhaMark } from "@/components/brand";
import { ThemeToggle } from "@/components/theme-toggle";
import { appEnvironment } from "@/lib/environment";
import { probeGateway } from "@/lib/gateway";

// Rendered on every request so the gateway status is a live result, never a build-time snapshot.
export const dynamic = "force-dynamic";

const APP_NAME = "Arohha Customer Web";

/** One example call, shown the way the Conversations page shows a real one. */
const EXAMPLE_CALL: ReadonlyArray<{
  speaker: "agent" | "caller";
  text: string;
  lang?: string;
  note?: { tone: "ok" | "warn"; text: string };
}> = [
  {
    speaker: "agent",
    lang: "te",
    text: "నమస్కారం అండి! నేను Kaveri Dental నుంచి దివ్య మాట్లాడుతున్నాను. మీకు ఎలా సహాయం చేయగలను?",
  },
  { speaker: "caller", text: "How much is a root canal? Are you open on Sunday?" },
  {
    speaker: "agent",
    text: "A root canal is ₹4,500, and on Sunday we are open from 10 am to 2 pm. Shall I note a visit for you?",
    note: { tone: "ok", text: "From your saved prices and hours" },
  },
  { speaker: "caller", text: "Do you accept my company's health insurance?" },
  {
    speaker: "agent",
    text: "I don't have that confirmed, so I won't guess. I have passed your question to the clinic.",
    note: { tone: "warn", text: "Saved to Needs you" },
  },
];

const STEPS = [
  {
    icon: UserPlus,
    title: "Hire an employee",
    text: "Pick its job, the language it greets in and its voice. About two minutes.",
    where: "Hire an employee",
  },
  {
    icon: BookOpenText,
    title: "Teach it your business",
    text: "Services, prices, hours and address. Type them or say them out loud.",
    where: "Business knowledge",
  },
  {
    icon: Play,
    title: "Hear it first",
    text: "Talk to it in your browser for free, or let it ring your own mobile.",
    where: "Practice call",
  },
  {
    icon: Phone,
    title: "Give it your calls",
    text: "Forward your existing mobile to it, or pick a city number from Arohha.",
    where: "Phone numbers",
  },
] as const;

const JOBS = [
  {
    icon: PhoneIncoming,
    title: "24/7 receptionist",
    text: "Answers your business calls at any hour, explains your prices, timings and address, and takes appointment requests.",
    meta: "Works on your forwarded mobile or an Arohha city number",
  },
  {
    icon: Lightning,
    title: "Instant lead caller",
    text: "Rings new enquiries from your website, Google Sheet, Meta lead ads or IndiaMART in about 30 seconds, while they still remember you.",
    meta: "Also connects to Shopify, Zoho CRM, LeadSquared, Practo and any app that can send a webhook",
  },
  {
    icon: Megaphone,
    title: "Campaign caller",
    text: "Works through a list you upload, calls only in the hours you allow, 9 am to 9 pm by default, and tries again when nobody picks up.",
    meta: "Starts once Arohha approves outgoing calls for your business",
  },
] as const;

const TRUST = [
  {
    icon: BookOpenText,
    title: "Quotes only what you saved",
    text: "Prices, timings, offers and your address come from your business knowledge, never from a guess.",
  },
  {
    icon: Question,
    title: "Asks you when it does not know",
    text: "A question it cannot answer is saved in Needs you, so nothing a caller asked gets lost.",
  },
  {
    icon: ChatCircleText,
    title: "A transcript for every call",
    text: "Read exactly what was said on any call, and see what each caller wanted.",
  },
  {
    icon: UserCircle,
    title: "Honest about being AI",
    text: "It says it is an AI assistant in its greeting, unless you choose a plain introduction.",
  },
  {
    icon: CurrencyInr,
    title: "Pay only for talk time",
    text: "Billed in 30-second steps. Unanswered calls and practice calls in your browser cost nothing.",
  },
] as const;

export default async function HomePage() {
  const environment = appEnvironment();
  const gateway = await probeGateway();

  return (
    <div className="site">
      <header className="site-head">
        <div className="site-wrap site-head-inner">
          <Link href="/" className="site-brand" aria-label="Arohha home">
            <ArohhaLogo size={28} />
          </Link>
          <nav className="site-nav" aria-label="Sections">
            <a className="site-link" href="#how">
              How it works
            </a>
            <a className="site-link" href="#jobs">
              What it does
            </a>
            <a className="site-link" href="#trust">
              Why you can trust it
            </a>
          </nav>
          <div className="site-head-actions">
            <ThemeToggle />
            <Link className="btn btn-ghost" href="/login">
              Sign in
            </Link>
            <Link className="btn btn-primary" href="/register">
              Create account
            </Link>
          </div>
        </div>
      </header>

      <main>
        <section className="site-wrap hero" aria-labelledby="hero-title">
          <div>
            <span className="hero-eyebrow">
              <span className="hero-eyebrow-dot" aria-hidden>
                <Headset size={12} weight="fill" />
              </span>
              AI phone employees for Indian businesses
            </span>
            <h1 id="hero-title">A phone employee that speaks your customers&apos; language.</h1>
            <p className="hero-lede">
              Arohha answers your business calls day and night, rings new leads back in about 30 seconds, and quotes
              only the prices and timings you have saved. Anything it cannot answer is kept for you to reply to.
            </p>
            <div className="hero-actions">
              <Link className="btn btn-primary btn-lg" href="/register">
                Create your business account <ArrowRight size={16} aria-hidden />
              </Link>
              <Link className="btn btn-lg" href="/login">
                Sign in
              </Link>
            </div>
            <p className="hero-note">No card needed to start. Practice calls in your browser are free.</p>
            <ul className="hero-langs" aria-label="Languages it speaks">
              <li lang="te">
                తెలుగు <span lang="en">Telugu</span>
              </li>
              <li lang="hi">
                हिन्दी <span lang="en">Hindi</span>
              </li>
              <li>
                English <span>Indian English</span>
              </li>
            </ul>
          </div>

          <figure className="hero-visual">
            <div className="panel hero-call">
              <div className="panel-head">
                <div className="cluster" style={{ gap: 10, flexWrap: "nowrap" }}>
                  <span className="hero-avatar" aria-hidden>
                    D
                  </span>
                  <div>
                    <div className="panel-title" style={{ fontSize: 14 }}>
                      Divya, front desk
                    </div>
                    <div className="panel-sub">Incoming call · greets in Telugu, switches to English</div>
                  </div>
                </div>
                <span className="mono faint" style={{ fontSize: 12 }}>
                  1:42
                </span>
              </div>
              <div className="panel-body">
                <div className="transcript">
                  {EXAMPLE_CALL.map((turn, i) => (
                    <div
                      key={i}
                      className="turn hero-turn"
                      data-speaker={turn.speaker}
                      data-flag={turn.note?.tone === "warn" ? "escalated" : undefined}
                      style={{ animationDelay: `${0.35 + i * 0.3}s` } as CSSProperties}
                    >
                      <div className="turn-bubble" lang={turn.lang}>
                        {turn.text}
                      </div>
                      {turn.note ? (
                        <div className="turn-meta">
                          {turn.note.tone === "ok" ? (
                            <CheckCircle size={13} weight="fill" className="text-ok" aria-hidden />
                          ) : (
                            <Question size={13} weight="fill" className="text-warn" aria-hidden />
                          )}
                          {turn.note.text}
                        </div>
                      ) : null}
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="panel hero-float">
              <div className="hero-float-head">
                <span className="glyph" data-tone="warn" aria-hidden>
                  <Question size={16} weight="fill" />
                </span>
                <div>
                  <strong>Needs you</strong>
                  <span>1 question from today&apos;s calls</span>
                </div>
              </div>
              <q>Do you accept my company&apos;s health insurance?</q>
            </div>

            <figcaption className="hero-caption">An example call, as it appears in your Conversations.</figcaption>
          </figure>
        </section>

        <section className="site-section" id="how" aria-labelledby="how-title">
          <div className="site-wrap">
            <div className="site-section-head">
              <div>
                <span className="site-kicker">How it works</span>
                <h2 id="how-title">From sign-up to real calls in four steps.</h2>
              </div>
              <p>
                Each step is a page in your portal, in this order. After that, every call, new lead and open question
                shows up in Conversations, Leads and Needs you.
              </p>
            </div>
            <ol className="steps panel site-steps">
              {STEPS.map((step, i) => {
                const StepIcon = step.icon;
                return (
                  <li key={step.title} className="step">
                    <span className="step-index">{i + 1}</span>
                    <span className="step-title">{step.title}</span>
                    <span className="step-text">{step.text}</span>
                    <span className="step-where">
                      <StepIcon size={13} aria-hidden /> {step.where}
                    </span>
                  </li>
                );
              })}
            </ol>
          </div>
        </section>

        <section className="site-section" id="jobs" aria-labelledby="jobs-title">
          <div className="site-wrap">
            <div className="site-section-head">
              <div>
                <span className="site-kicker">What it does</span>
                <h2 id="jobs-title">Three jobs. Hire one, or all three.</h2>
              </div>
              <p>
                Every employee reads the same business knowledge, so callers hear the same prices whether they ring you
                or you ring them.
              </p>
            </div>
            <div className="job-list">
              {JOBS.map((job) => {
                const JobIcon = job.icon;
                return (
                  <article key={job.title} className="job-row">
                    <span className="glyph" aria-hidden>
                      <JobIcon size={16} />
                    </span>
                    <h3>{job.title}</h3>
                    <p>{job.text}</p>
                    <span className="job-meta">{job.meta}</span>
                  </article>
                );
              })}
            </div>
          </div>
        </section>

        <section className="site-section" id="trust" aria-labelledby="trust-title">
          <div className="site-wrap trust">
            <div className="trust-intro">
              <span className="site-kicker" style={{ marginBottom: 0 }}>
                Why you can trust it
              </span>
              <h2 id="trust-title">It would rather ask you than guess.</h2>
              <p>
                Arohha speaks only from the facts you saved, and every call leaves a record you can check whenever you
                like.
              </p>
            </div>
            <ul className="trust-list">
              {TRUST.map((item) => {
                const TrustIcon = item.icon;
                return (
                  <li key={item.title} className="trust-item">
                    <span className="glyph" aria-hidden>
                      <TrustIcon size={16} />
                    </span>
                    <div>
                      <strong>{item.title}</strong>
                      <span>{item.text}</span>
                    </div>
                  </li>
                );
              })}
            </ul>
          </div>
        </section>

        <section className="site-wrap" aria-labelledby="cta-title">
          <div className="site-cta">
            <div>
              <h2 id="cta-title">Hear your own employee today.</h2>
              <p>Create an account, teach it your prices, and talk to it in your browser for free.</p>
            </div>
            <div className="cluster" style={{ gap: 10 }}>
              <Link className="btn btn-primary btn-lg" href="/register">
                Create your business account
              </Link>
              <Link className="btn btn-lg" href="/login">
                Sign in
              </Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="site-foot">
        <div className="site-wrap site-foot-inner">
          <span className="cluster" style={{ gap: 8 }}>
            <ArohhaMark size={18} />
            {APP_NAME}
          </span>
          <dl className="site-status" aria-label="System status">
            <div>
              <dt>Environment</dt>
              <dd className="mono">{environment}</dd>
            </div>
            <div>
              <dt>API gateway</dt>
              <dd>
                {gateway.reachable ? (
                  <span className="text-ok">Reachable</span>
                ) : (
                  <span className="text-bad">Not reachable</span>
                )}{" "}
                <span className="faint">
                  ({gateway.detail}, {gateway.latencyMs} ms)
                </span>
              </dd>
            </div>
          </dl>
          <Link href="/portal">Open your workspace</Link>
        </div>
      </footer>
    </div>
  );
}
