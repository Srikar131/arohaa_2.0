import type { Metadata } from "next";

import { LabTabs } from "@/components/lab-tabs";
import { LiveCall } from "@/components/live-call";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getLabOptions, getTenants } from "@/lib/backend";

export const metadata: Metadata = { title: "Try a business" };
export const dynamic = "force-dynamic";

export default async function LivePage({
  searchParams,
}: {
  searchParams: Promise<{ business?: string; employee?: string }>;
}) {
  // The AI employees page's Test button names the business and the employee to try.
  const { business, employee } = await searchParams;
  const [options, tenants] = await Promise.all([attempt(getLabOptions), attempt(getTenants)]);
  return (
    <>
      <PageHead
        title="Voice lab"
        lead="Run a real business's saved facts, employee and wallet in a browser call, a call to the owner's phone, or a chat."
      />
      <LabTabs />
      {options.error ? <Problem error={options.error} /> : null}
      {tenants.error ? <Problem error={tenants.error} /> : null}
      {options.data && tenants.data ? (
        <LiveCall
          options={options.data}
          tenants={tenants.data}
          fixedMode="tenant"
          initialTenant={business}
          initialAgentId={employee}
        />
      ) : null}
    </>
  );
}
