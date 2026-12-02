import Link from "next/link";

import { appEnvironment } from "@/lib/environment";
import { probeGateway } from "@/lib/gateway";

import styles from "./page.module.css";

// Rendered on every request so the gateway status is a live result, never a build-time snapshot.
export const dynamic = "force-dynamic";

const APP_NAME = "Arohha Customer Web";

export default async function HomePage() {
  const environment = appEnvironment();
  const gateway = await probeGateway();

  return (
    <main className={styles.main}>
      <section className={styles.card}>
        <h1 className={styles.title}>{APP_NAME}</h1>
        <p className={styles.subtitle}>
          Hire AI voice employees for Inbound Reception, Instant Lead Calling (&lt;30s), and Bulk Campaigns in
          Telugu, Hindi &amp; Indian English — backed by Zero-Guess verified business facts.
        </p>

        <div className="template-grid" style={{ margin: "16px 0" }}>
          <div className="template-card">
            <strong style={{ fontSize: 13 }}>1. Free Starter Credits</strong>
            <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
              Build your AI employee and test on your own phone right after signup.
            </div>
          </div>
          <div className="template-card">
            <strong style={{ fontSize: 13 }}>2. Zero-Guess Facts</strong>
            <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
              Quotes only verified prices &amp; timings; escalates unknown questions to you.
            </div>
          </div>
          <div className="template-card">
            <strong style={{ fontSize: 13 }}>3. Go Live Anytime</strong>
            <div className="muted" style={{ fontSize: 12, marginTop: 4 }}>
              Attach a regional Indian number or forward your existing phone when ready.
            </div>
          </div>
        </div>

        <div className={styles.actions}>
          <Link className="btn btn-primary" href="/register">
            Start Free with Starter Credits
          </Link>
          <Link className="btn" href="/login">
            Business Sign In
          </Link>
          <Link className="btn" href="/portal">
            Open Workspace
          </Link>
        </div>

        <dl className={styles.rows} style={{ marginTop: 20, fontSize: 12 }}>
          <dt>Environment</dt>
          <dd>{environment}</dd>
          <dt>API gateway</dt>
          <dd>
            {gateway.reachable ? (
              <span className={styles.ok}>Reachable</span>
            ) : (
              <span className={styles.bad}>Not reachable</span>
            )}{" "}
            <span className={styles.detail}>
              ({gateway.detail}, {gateway.latencyMs} ms)
            </span>
          </dd>
        </dl>
      </section>
    </main>
  );
}
