import type { Metadata } from "next";

import { ModelLab } from "@/components/model-lab";
import { attempt, PageHead, Problem } from "@/components/ui";
import { VoiceLab } from "@/components/voice-lab";
import { getLabOptions, getTenants } from "@/lib/backend";

export const metadata: Metadata = { title: "Voices and models" };
export const dynamic = "force-dynamic";

export default async function VoicesPage() {
  const [options, tenants] = await Promise.all([attempt(getLabOptions), attempt(getTenants)]);
  return (
    <>
      <PageHead
        title="Voices and models"
        lead="Hear voices from every engine read the same sentence, your cloned voices included, and put the same question to every model. Both run on the Mumbai server against the live vendors."
      />
      {options.error ? <Problem error={options.error} /> : null}
      {tenants.error ? <Problem error={tenants.error} /> : null}
      {options.data ? (
        <div className="stack" style={{ gap: 20 }}>
          <VoiceLab options={options.data} />
          {tenants.data ? <ModelLab options={options.data} tenants={tenants.data} /> : null}
        </div>
      ) : null}
    </>
  );
}
