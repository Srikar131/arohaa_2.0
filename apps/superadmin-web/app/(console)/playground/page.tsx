import type { Metadata } from "next";
import Link from "next/link";

import { LabTabs } from "@/components/lab-tabs";
import { LiveCall } from "@/components/live-call";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getLabOptions } from "@/lib/backend";

export const metadata: Metadata = { title: "Voice lab" };
export const dynamic = "force-dynamic";

export default async function ProductPlaygroundPage() {
  const options = await attempt(getLabOptions);
  return (
    <>
      <PageHead
        title="Voice lab"
        lead="Test voices, models, prompts and Sarvam speech speed, and place browser or phone calls, before you change what customers get."
      >
        <Link className="btn" href="/plans">
          Apply to Plans &amp; Rates →
        </Link>
      </PageHead>
      <LabTabs />
      {options.error ? <Problem error={options.error} /> : null}
      {options.data ? <LiveCall options={options.data} tenants={[]} fixedMode="sandbox" /> : null}
    </>
  );
}
