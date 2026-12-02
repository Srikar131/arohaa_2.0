import type { Metadata } from "next";

import { LabTabs } from "@/components/lab-tabs";
import { LiveCall } from "@/components/live-call";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getLabOptions, getTenants } from "@/lib/backend";

export const metadata: Metadata = { title: "Tenant Live Simulator" };
export const dynamic = "force-dynamic";

export default async function LivePage() {
  const [options, tenants] = await Promise.all([attempt(getLabOptions), attempt(getTenants)]);
  return (
    <>
      <PageHead
        title="Voice & Agent R&D Lab"
        lead="Simulate a signed-up business tenant's active Fact-Graph, AI Employee, and wallet over browser voice, owner phone, or interactive chat."
      />
      <LabTabs />
      {options.error ? <Problem error={options.error} /> : null}
      {tenants.error ? <Problem error={tenants.error} /> : null}
      {options.data && tenants.data ? (
        <LiveCall options={options.data} tenants={tenants.data} fixedMode="tenant" />
      ) : null}
    </>
  );
}
