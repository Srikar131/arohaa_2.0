import { describe, expect, it } from "vitest";

import { languagesOf, roleLabel, testBlocker, testHref, voiceOf, workOf } from "@/lib/employees";
import type { EmployeeRow, TtsEngineOption } from "@/lib/types";

const SUNNY: EmployeeRow = {
  agent_id: "0b6f7a52-1c1e-4a39-9d55-4bd0b7a1e001",
  name: "Front desk",
  role: "INBOUND_RECEPTIONIST",
  persona_name: "Sunny",
  primary_language: "te-IN",
  supported_languages: ["te-IN", "en-IN", "hi-IN"],
  voice_config: { tts_engine: "sarvam_clone", voices: { "te-IN": "sunny" } },
  is_active: true,
  created_at: "2026-12-01T10:00:00Z",
  updated_at: "2026-12-06T10:00:00Z",
  default_incoming: true,
  default_outgoing: true,
  tenant_id: "5d1c2b0e-7f3a-4c55-8e1a-1f2b3c4d5e6f",
  tenant: "smile-dental",
  tenant_name: "Smile Dental",
  account_status: "ACTIVE",
  answers_forwarded: false,
  active_fact_version: 3,
  phone_lines: ["+914048501101"],
  campaigns_running: 2,
  calls_30d: 7,
  last_call_at: "2026-12-06T09:00:00Z",
  reply_ms_30d: 980,
};

const ENGINES: TtsEngineOption[] = [
  {
    id: "sarvam",
    label: "Sarvam Bulbul v2",
    model: "bulbul:v2",
    india: true,
    available: true,
    reason: null,
    voices: { "te-IN": [{ id: "kavitha_te_conversation", name: "Kavitha", note: "" }] },
  },
  {
    id: "sarvam_clone",
    label: "Sarvam cloned voices",
    model: "bulbul:v3",
    india: true,
    available: true,
    reason: null,
    voices: { "te-IN": [{ id: "sunny", name: "Sunny (cloned)", note: "" }] },
  },
];

describe("the AI employees page", () => {
  it("names the job, the languages and the voice in plain words", () => {
    expect(roleLabel("INBOUND_RECEPTIONIST")).toBe("24/7 receptionist");
    expect(roleLabel("SOMETHING_NEW")).toBe("something new");
    expect(languagesOf(SUNNY)).toBe("Telugu, also English and Hindi");
    expect(languagesOf({ ...SUNNY, voice_config: { language_mode: "STRICT" } })).toBe("Telugu");
    expect(voiceOf(SUNNY, ENGINES)).toEqual({ name: "Sunny (cloned)", engine: "Sarvam cloned voices" });
    // No voice of its own: the plan's applies. A voice the list does not hold shows by its id.
    expect(voiceOf({ ...SUNNY, voice_config: {} }, ENGINES)).toEqual({ name: "The plan's voice", engine: null });
    expect(voiceOf({ ...SUNNY, voice_config: { voices: { "te-IN": "gone" } } }, ENGINES)).toEqual({
      name: "gone",
      engine: null,
    });
  });

  it("lists the real calls an employee takes, and why a paused one takes none", () => {
    expect(workOf(SUNNY)).toEqual({
      takes: ["Line +914048501101", "2 running campaigns", "Default for incoming calls", "Default for outgoing calls"],
      note: null,
    });
    const paused = { ...SUNNY, is_active: false, default_incoming: false, default_outgoing: false };
    expect(workOf(paused)).toEqual({
      takes: [],
      note: "Paused. What is set to it (Line +914048501101, 2 running campaigns) goes to the default employee meanwhile.",
    });
    const spare = { ...SUNNY, phone_lines: [], campaigns_running: 0, default_incoming: false, default_outgoing: false };
    expect(workOf(spare).note).toBe("No line, forwarding or campaign is set to it yet.");
    expect(workOf({ ...SUNNY, active_fact_version: null }).takes).toEqual([]);
  });

  it("tests in the Voice Lab with the business and employee chosen, once the business has facts", () => {
    expect(testHref(SUNNY)).toBe(`/live?business=smile-dental&employee=${SUNNY.agent_id}`);
    expect(testBlocker(SUNNY)).toBeNull();
    // A paused employee is tested like any other.
    expect(testBlocker({ ...SUNNY, is_active: false })).toBeNull();
    expect(testBlocker({ ...SUNNY, active_fact_version: null })).toMatch(/no saved facts/);
  });
});
