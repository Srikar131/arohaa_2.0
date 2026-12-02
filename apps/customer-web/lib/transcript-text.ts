// A call's transcript as plain text, and a way to hand it to the person as a file.
//
// The text is built from the lines already on the page, so it shows exactly what the person can
// read there: the same redactions, nothing more.

export interface TranscriptLine {
  speaker?: string;
  text?: string;
  at_ms?: number;
}

function clockAt(ms: number | undefined): string {
  const total = typeof ms === "number" && Number.isFinite(ms) && ms > 0 ? Math.floor(ms / 1000) : 0;
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
}

/** One line per thing said: "[0:07] Caller: ...". System entries are left out. */
export function transcriptText(callId: string, lines: readonly TranscriptLine[]): string {
  const said = lines
    .filter((line) => (line.speaker === "caller" || line.speaker === "agent") && line.text)
    .map((line) => `[${clockAt(line.at_ms)}] ${line.speaker === "agent" ? "Agent" : "Caller"}: ${line.text}`);
  return [`Call ${callId}`, "", ...said, ""].join("\n");
}

/** Save text as a file from the browser. */
export function downloadText(filename: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/plain;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}
