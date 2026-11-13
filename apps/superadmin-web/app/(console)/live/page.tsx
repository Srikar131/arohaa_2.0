import type { Metadata } from "next";

import { LiveCall } from "@/components/live-call";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getLabOptions, getTenants } from "@/lib/backend";

export const metadata: Metadata = { title: "Live call" };
export const dynamic = "force-dynamic";

export default async function LivePage() {
  const [options, tenants] = await Promise.all([attempt(getLabOptions), attempt(getTenants)]);
  return (
    <>
      <PageHead
        title="Live call"
        lead="Talk to the agent from this browser, on the model, voice engine and voices you choose. It runs on the Mumbai server against the live vendors."
      />
      {options.error ? <Problem error={options.error} /> : null}
      {tenants.error ? <Problem error={tenants.error} /> : null}
      {options.data && tenants.data ? <LiveCall options={options.data} tenants={tenants.data} /> : null}
    </>
  );
}
