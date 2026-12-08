import type { Metadata } from "next";

import { LiveLogViewer } from "@/components/live-log-viewer";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getSystemLogs } from "@/lib/backend";

export const metadata: Metadata = { title: "Live logs" };
export const dynamic = "force-dynamic";

export default async function LiveLogsPage() {
  const loaded = await attempt(() => getSystemLogs({ limit: 250 }));

  return (
    <>
      <PageHead
        title="Live logs"
        lead="Every API request, voice turn, SIP event, billing pulse, cost summary and audit action as it happens. Refreshes every 2 seconds."
      />
      {loaded.error ? <Problem error={loaded.error} /> : null}
      <LiveLogViewer
        initial={loaded.data ?? { logs: [], worker_reachable: false }}
      />
    </>
  );
}
