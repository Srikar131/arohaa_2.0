import { describe, expect, it } from "vitest";

import { groupTurns } from "@/components/transcript";
import { callStatus, clock, dateTime, duration, reason, rupees, waitTone } from "@/lib/format";
import type { TranscriptEntry } from "@/lib/types";

describe("formatting", () => {
  it("writes durations the way the console shows them", () => {
    expect(duration(840)).toBe("840 ms");
    expect(duration(1956)).toBe("1.96 s");
    expect(duration(null)).toBe("n/a");
    expect(clock(75.9)).toBe("1:15");
    expect(clock(-3)).toBe("0:00");
    expect(rupees(300)).toBe("₹3.00");
  });

  it("shows times in India time", () => {
    expect(dateTime("2026-11-12T22:28:33.435047+00:00")).toContain("03:58:33");
    expect(dateTime(null)).toBe("");
  });

  it("grades the caller's wait against the 1.2 s target", () => {
    expect(waitTone(1200)).toBe("ok");
    expect(waitTone(1900)).toBe("warn");
    expect(waitTone(2200)).toBe("bad");
    expect(waitTone(null)).toBe("neutral");
  });

  it("names statuses and reasons, and passes unknown ones through", () => {
    expect(callStatus("ESCALATED_NEEDS_YOU")).toEqual({ label: "Needs you", tone: "warn" });
    expect(callStatus("SOMETHING_NEW").label).toBe("SOMETHING_NEW");
    expect(reason("LLM_FAILED")).toBe("The model did not answer in time");
    expect(reason("PRICE_NOT_IN_FACTS")).toBe("price not in facts");
  });
});

describe("grouping a transcript into turns", () => {
  it("puts lines and the turn summary together, with the greeting first", () => {
    const entries = [
      { speaker: "system", kind: "ENGINE", at_ms: 0, engine: {} },
      { speaker: "agent", text: "Hello", at_ms: 300, kind: "GREETING", turn: 0 },
      { speaker: "caller", text: "price?", at_ms: 4000, language: "en-IN", turn: 1 },
      { speaker: "agent", text: "6 rupees.", at_ms: 5900, kind: "PRICE", turn: 1 },
      { speaker: "system", kind: "TURN", turn: 1, at_ms: 8000, ms: {}, reasons: [], escalated: false },
      { speaker: "system", kind: "ENDED", at_ms: 9000, reason: "caller left" },
    ] as unknown as TranscriptEntry[];
    const turns = groupTurns(entries);
    expect(turns.map((turn) => turn.number)).toEqual([0, 1]);
    expect(turns[0]?.lines).toHaveLength(1);
    expect(turns[0]?.summary).toBeNull();
    expect(turns[1]?.lines.map((line) => line.speaker)).toEqual(["caller", "agent"]);
    expect(turns[1]?.summary?.turn).toBe(1);
  });
});
