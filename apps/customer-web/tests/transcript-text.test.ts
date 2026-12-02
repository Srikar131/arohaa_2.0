import { describe, expect, it } from "vitest";

import { transcriptText } from "@/lib/transcript-text";

describe("the downloadable transcript", () => {
  it("lists what each side said with its time, and leaves system entries out", () => {
    const text = transcriptText("c-1", [
      { speaker: "system", at_ms: 0 },
      { speaker: "agent", text: "నమస్కారం అండి.", at_ms: 900 },
      { speaker: "caller", text: "price entha?", at_ms: 7400 },
      { speaker: "system", text: "TURN", at_ms: 7500 },
      { speaker: "agent", text: "Consultation 400 రూపాయలు అండి.", at_ms: 65200 },
    ]);

    expect(text).toBe(
      [
        "Call c-1",
        "",
        "[0:00] Agent: నమస్కారం అండి.",
        "[0:07] Caller: price entha?",
        "[1:05] Agent: Consultation 400 రూపాయలు అండి.",
        "",
      ].join("\n"),
    );
  });
});
