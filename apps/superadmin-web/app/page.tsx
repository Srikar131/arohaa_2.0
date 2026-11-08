import { appEnvironment } from "@/lib/environment";
import { probeGateway } from "@/lib/gateway";

import styles from "./page.module.css";

// Rendered on every request so the gateway status is a live result, never a build-time snapshot.
export const dynamic = "force-dynamic";

const APP_NAME = "Arohha Superadmin Web";

export default async function HomePage() {
  const environment = appEnvironment();
  const gateway = await probeGateway();

  return (
    <main className={styles.main}>
      <section className={styles.card}>
        <h1 className={styles.title}>{APP_NAME}</h1>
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
      </section>
    </main>
  );
}
