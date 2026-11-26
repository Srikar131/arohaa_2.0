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
          AI Voice Revenue Agents — Zero-hallucination Telugu, Hindi & Indian English calling in under 500 ms.
        </p>
        <dl className={styles.rows}>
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
        <div className={styles.actions}>
          <Link className="btn btn-primary" href="/login">
            Business Sign In
          </Link>
          <Link className="btn" href="/register">
            Create Business Account
          </Link>
          <Link className="btn" href="/portal">
            Open Portal
          </Link>
        </div>
      </section>
    </main>
  );
}
