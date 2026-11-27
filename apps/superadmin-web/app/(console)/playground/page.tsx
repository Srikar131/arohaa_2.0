import type { Metadata } from "next";
import Link from "next/link";

import { LiveCall } from "@/components/live-call";
import { attempt, PageHead, Problem } from "@/components/ui";
import { getLabOptions } from "@/lib/backend";

export const metadata: Metadata = { title: "Product Playground" };
export const dynamic = "force-dynamic";

export default async function ProductPlaygroundPage() {
  const options = await attempt(getLabOptions);
  return (
    <>
      <PageHead
        title="Product Playground"
        lead="Internal testing lab for voices, LLMs, prompts, Sarvam ASR/TTS speed, and live browser/phone calls before publishing changes to customer plans. Completely independent of business tenants and wallets."
      >
        <div className="row" style={{ gap: 8 }}>
          <Link className="btn" href="/voices">
            Voices &amp; Models
          </Link>
          <Link className="btn" href="/plans">
            Apply to Plans &amp; Rates →
          </Link>
        </div>
      </PageHead>
      {options.error ? <Problem error={options.error} /> : null}
      {options.data ? <LiveCall options={options.data} tenants={[]} fixedMode="sandbox" /> : null}
    </>
  );
}
