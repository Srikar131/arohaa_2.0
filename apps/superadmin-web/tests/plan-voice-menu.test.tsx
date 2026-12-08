import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { PlanVoiceMenu } from "@/components/plan-voice-menu";
import type { PlanVoiceMenuEntry, TtsEngineOption } from "@/lib/types";

const ENGINES: TtsEngineOption[] = [
  {
    id: "sarvam",
    label: "Sarvam Bulbul v4 Flash",
    model: "bulbul:v4",
    india: true,
    available: true,
    reason: null,
    voices: {
      "te-IN": [
        { id: "kavitha_te_conversation", name: "kavitha_te_conversation", note: "" },
        { id: "tarun_te_narration", name: "tarun_te_narration", note: "" },
      ],
      "hi-IN": [{ id: "simran_hi_conversation", name: "simran_hi_conversation", note: "" }],
      "en-IN": [],
    },
  },
  {
    id: "sarvam_clone",
    label: "Sarvam, your cloned voices",
    model: "sarvam-instant-voice-cloning",
    india: true,
    available: true,
    reason: null,
    voices: {
      "te-IN": [{ id: "svc-1", name: "sunny", note: "your clone" }],
      "hi-IN": [{ id: "svc-1", name: "sunny", note: "your clone" }],
      "en-IN": [{ id: "svc-1", name: "sunny", note: "your clone" }],
    },
  },
];

const SUNNY: PlanVoiceMenuEntry = {
  engine: "sarvam_clone",
  id: "svc-1",
  name: "sunny",
  languages: ["te-IN", "hi-IN", "en-IN"],
  clone: true,
};

function render(initial: PlanVoiceMenuEntry[]): string {
  return renderToStaticMarkup(<PlanVoiceMenu engines={ENGINES} initial={initial} />);
}

describe("the voices a plan offers", () => {
  it("offers every listed voice in one click while the list is empty", () => {
    const html = render([]);
    expect(html).toContain("None ticked: businesses on this plan get the standard India-hosted Sarvam voices");
    expect(html).toContain("Tick all 4");
    expect(html).not.toContain("Untick all");
  });

  it("counts the ticked voices per language and warns about a clone", () => {
    const html = render([SUNNY]);
    expect(html).toContain("Voices per language: Telugu 1 · Hindi 1 · English 1.");
    expect(html).toContain("A cloned voice is on this list.");
    expect(html).toContain("Tick all 3");
    expect(html).toContain("Untick all 1");
  });

  it("warns when a language has no voice on the list", () => {
    const tarun: PlanVoiceMenuEntry = {
      engine: "sarvam",
      id: "tarun_te_narration",
      name: "Tarun",
      languages: ["te-IN"],
    };
    expect(render([tarun])).toContain("No Hindi or English voice is ticked.");
  });
});
