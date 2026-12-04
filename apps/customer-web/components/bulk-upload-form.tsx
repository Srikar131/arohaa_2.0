"use client";

import { FileArrowUp, UploadSimple } from "@phosphor-icons/react";
import { type ChangeEvent, useState } from "react";
import { useFormStatus } from "react-dom";

import type { CampaignItem } from "@/lib/customer-api";

const PHONE_HEADER =
  /^(phone|mobile|number|contact|whatsapp|phone number|mobile number)/i;

function cellsOf(line: string) {
  return line.split(/[\t,|;]/).map((cell) => cell.trim().replace(/^"|"$/g, ""));
}

/**
 * Turns a spreadsheet export into the "number, name, note" lines the gateway expects.
 * A header row is used to find the phone and name columns in any order; other columns become the note.
 */
function linesFromFile(raw: string): string[] {
  const lines = raw
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter(Boolean);
  if (lines.length === 0) return [];
  const header = cellsOf(lines[0] ?? "").map((h) => h.toLowerCase());
  const phoneIdx = header.findIndex((h) => PHONE_HEADER.test(h));
  if (phoneIdx === -1) return lines;
  const nameIdx = header.findIndex(
    (h, i) => i !== phoneIdx && h.includes("name"),
  );
  const noteIdx = header
    .map((_, i) => i)
    .filter((i) => i !== phoneIdx && i !== nameIdx);
  return lines
    .slice(1)
    .map((line) => {
      const cells = cellsOf(line);
      const fields = [
        cells[phoneIdx] ?? "",
        nameIdx >= 0 ? (cells[nameIdx] ?? "") : "",
        noteIdx
          .map((i) => cells[i])
          .filter(Boolean)
          .join(" "),
      ];
      while (fields.length > 1 && !fields[fields.length - 1]) fields.pop();
      return fields.join(", ");
    })
    .filter((line) => Boolean(cellsOf(line)[0]));
}

function countPeople(text: string) {
  return text.split(/\r?\n/).filter((line) => Boolean(cellsOf(line.trim())[0]))
    .length;
}

function SubmitButton({ count }: { count: number }) {
  const { pending } = useFormStatus();
  return (
    <button
      className="btn btn-primary"
      type="submit"
      disabled={pending || count === 0}
    >
      <UploadSimple size={16} aria-hidden />
      {pending
        ? "Adding..."
        : count > 0
          ? `Add ${count} ${count === 1 ? "person" : "people"}`
          : "Add people"}
    </button>
  );
}

/** Paste or load a list of people for a campaign. Pass `lockCampaign` when the campaign is already chosen. */
export function BulkUploadForm({
  campaigns,
  defaultCampaignId,
  lockCampaign,
  action,
}: {
  campaigns: CampaignItem[];
  defaultCampaignId?: string;
  lockCampaign?: boolean;
  action: (formData: FormData) => void | Promise<void>;
}) {
  const [leadsText, setLeadsText] = useState("");
  const [fileName, setFileName] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);
  const count = countPeople(leadsText);

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    try {
      const lines = linesFromFile(await file.text());
      setFileName(file.name);
      setFileError(
        lines.length === 0 ? "That file has no phone numbers in it." : null,
      );
      setLeadsText((current) =>
        [current.trim(), ...lines].filter(Boolean).join("\n"),
      );
    } catch {
      setFileError(
        "That file could not be read. Save it as CSV and try again.",
      );
    }
  };

  if (campaigns.length === 0) {
    return (
      <p className="muted" style={{ margin: 0, fontSize: 13.5 }}>
        Create a campaign first, then add the people it should call.
      </p>
    );
  }

  return (
    <form action={action} className="stack">
      {lockCampaign && defaultCampaignId ? (
        <input type="hidden" name="campaign_id" value={defaultCampaignId} />
      ) : (
        <label className="field">
          <span>Campaign</span>
          <select
            className="select"
            name="campaign_id"
            defaultValue={defaultCampaignId || campaigns[0]?.campaign_id}
            required
          >
            {campaigns.map((c) => (
              <option key={c.campaign_id} value={c.campaign_id}>
                {c.name} · {c.lead_count}{" "}
                {c.lead_count === 1 ? "person" : "people"}
              </option>
            ))}
          </select>
        </label>
      )}

      <label className="field">
        <span>People to call</span>
        <textarea
          className="textarea"
          name="leads_text"
          rows={6}
          value={leadsText}
          onChange={(e) => setLeadsText(e.target.value)}
          placeholder={
            "+919876543210, Ravi, Asked about a 2BHK\n9876501234, Priya, Wanted the fee details"
          }
          spellCheck={false}
          required
        />
        <span className="field-hint">
          One person per line: number, then name and a note if you have them.
        </span>
      </label>

      <div className="spread" style={{ flexWrap: "wrap", gap: 10 }}>
        <label className="btn btn-sm file-pick">
          <FileArrowUp size={14} aria-hidden />
          {fileName ? "Add another file" : "Load a CSV file"}
          <input
            type="file"
            accept=".csv,.txt,text/csv,text/plain"
            onChange={handleFile}
            className="visually-hidden"
          />
        </label>
        <span className="faint" style={{ fontSize: 12.5 }} aria-live="polite">
          {fileName ? `Loaded ${fileName}. ` : ""}
          {count > 0 ? `${count} ready to add` : "Nothing added yet"}
        </span>
      </div>
      {fileError ? (
        <p
          className="text-bad"
          role="alert"
          style={{ margin: 0, fontSize: 12.5 }}
        >
          {fileError}
        </p>
      ) : null}

      <div>
        <SubmitButton count={count} />
      </div>
    </form>
  );
}
