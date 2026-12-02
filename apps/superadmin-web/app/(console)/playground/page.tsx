import type { Metadata } from "next";
import Link from "next/link";

import { LabTabs } from "@/components/lab-tabs";
import { LiveCall } from "@/components/live-call";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getLabOptions } from "@/lib/backend";

export const metadata: Metadata = { title: "Voice & Agent Lab" };
export const dynamic = "force-dynamic";

export default async function ProductPlaygroundPage() {
  const options = await attempt(getLabOptions);
  return (
    <>
      <PageHead
        title="Voice & Agent R&D Lab"
        lead="Internal testing lab for voices, LLMs, prompts, Sarvam ASR/TTS speed, and live browser/phone calls before publishing changes to customer plans."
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
