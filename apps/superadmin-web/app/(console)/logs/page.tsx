import type { Metadata } from "next";

import { LiveLogViewer } from "@/components/live-log-viewer";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getSystemLogs } from "@/lib/backend";

export const metadata: Metadata = { title: "Live Logs" };
export const dynamic = "force-dynamic";

export default async function LiveLogsPage() {
  const loaded = await attempt(() => getSystemLogs({ limit: 250 }));

  return (
    <>
      <PageHead
        title="Live System & Call Logs"
        lead="Real-time stream of every API click, voice turn, SIP event, billing pulse, COGS summary, and audit action (auto-refreshes every 2 s)."
      />
      {loaded.error ? <Problem error={loaded.error} /> : null}
      <LiveLogViewer
        initial={loaded.data ?? { logs: [], worker_reachable: false }}
      />
    </>
  );
}
