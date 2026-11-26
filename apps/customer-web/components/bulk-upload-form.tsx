"use client";

import { useState, type ChangeEvent } from "react";

import type { CampaignItem } from "@/lib/customer-api";

export function BulkUploadForm({
  campaigns,
  defaultCampaignId,
  action,
}: {
  campaigns: CampaignItem[];
  defaultCampaignId?: string;
  action: (formData: FormData) => void | Promise<void>;
}) {
  const [leadsText, setLeadsText] = useState("");
  const [fileName, setFileName] = useState<string | null>(null);

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setFileName(file.name);
    const raw = await file.text();
    const lines = raw
      .split(/\r?\n/)
      .map((l) => l.trim())
      .filter(Boolean);
    const cleaned =
      lines.length > 0 && /^(phone|mobile|number|contact)/i.test(lines[0] ?? "")
        ? lines.slice(1)
        : lines;
    setLeadsText(cleaned.join("\n"));
  };

  if (campaigns.length === 0) {
    return (
      <p className="muted" style={{ margin: 0, fontSize: 14 }}>
        Create an outbound campaign first (Card 1), then upload your bulk customer phone numbers here.
      </p>
    );
  }

  return (
    <form action={action} style={{ display: "grid", gap: 12 }}>
      <div className="form-grid">
        <label className="field">
          <span>Target Campaign</span>
          <select name="campaign_id" defaultValue={defaultCampaignId || campaigns[0]?.campaign_id} required>
            {campaigns.map((c) => (
              <option key={c.campaign_id} value={c.campaign_id}>
                {c.name} ({c.status} • {c.lead_count} leads)
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          <span>Upload CSV / TXT File (Optional)</span>
          <input type="file" accept=".csv,.txt" onChange={handleFile} />
        </label>
      </div>

      {fileName ? (
        <span className="muted" style={{ fontSize: 12 }}>
          Loaded from <strong>{fileName}</strong> — verify numbers below and click Upload.
        </span>
      ) : null}

      <label className="field">
        <span>Phone Numbers List (one per line: +919876543210 or +919876543210, Name, Enquiry Note)</span>
        <textarea
          name="leads_text"
          rows={5}
          value={leadsText}
          onChange={(e) => setLeadsText(e.target.value)}
          placeholder={"+919876543210, Ravi, Interested in 2BHK\n9876501234, Priya, Requested fee details"}
          required
        />
      </label>

      <div>
        <button className="btn btn-primary" type="submit">
          Upload Numbers to Campaign
        </button>
      </div>
    </form>
  );
}
