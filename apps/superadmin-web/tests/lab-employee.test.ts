import { afterEach, describe, expect, it, vi } from "vitest";

import {
  addVersion,
  currentVersion,
  DAYS,
  fromFramed,
  hoursText,
  itemLine,
  loadStore,
  parseHours,
  parseItems,
  presetEmployee,
  sameEmployee,
  sandboxPayload,
  saveStore,
  testTranscript,
  toFramerInput,
  type FramedEmployee,
  type LabVersion,
  type SavedEmployee,
} from "@/lib/lab-employee";

const FRAMED: FramedEmployee = {
  brand_name: "Glow Salon",
  business_type: "beauty salon",
  persona_name: "Meena",
  gender: "female",
  agent_role: "INBOUND_RECEPTIONIST",
  primary_language: "te-IN",
  language_mode: "STRICT",
  persona_description: "Meena is the salon's cheerful receptionist.",
  call_purpose: "",
  system_instructions: "- Speak simple Telugu.\n- Offer to book a slot.",
  custom_greeting: "నమస్కారం, {brand} నుండి {persona} మాట్లాడుతున్నాను.",
  about_lines: ["A salon in Kukatpally.", "Walk-ins are welcome."],
  items: [
    {
      name: "Haircut",
      price_inr: 300,
      min_price_inr: null,
      max_price_inr: null,
      duration_mins: 30,
      synonyms: ["hair cut", "trim"],
    },
    {
      name: "Bridal makeup",
      price_inr: null,
      min_price_inr: 8000,
      max_price_inr: 15000,
      duration_mins: null,
      synonyms: [],
    },
  ],
  offers: ["20% off facials on weekdays"],
  policies: [
    { key: "home_service", value: false },
    { key: "upi_accepted", value: true },
  ],
  address: "",
  hours: [
    { days: ["tue", "wed", "thu", "fri", "sat"], opens: "10:00", closes: "13:00" },
    { days: ["tue", "wed", "thu", "fri", "sat"], opens: "16:00", closes: "21:00" },
    { days: ["sun"], opens: "10:00", closes: "14:00" },
  ],
  test_questions: ["Haircut ఎంత?"],
  missing: ["Address"],
  changes: "",
};

function version(note: string): Omit<LabVersion, "number" | "at"> {
  return { how: "edits", note, employee: fromFramed(FRAMED), questions: [], missing: [] };
}

function saved(id: string, updated: string, versions = 1): SavedEmployee {
  let employee: SavedEmployee = { id, brief: "", versions: [], current: 0, updated };
  for (let n = 0; n < versions; n += 1) employee = addVersion(employee, version(`v${n + 1}`), updated);
  return employee;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the test employee's services", () => {
  it("write as form lines and read back the same way the call reads them", () => {
    const text = FRAMED.items.map(itemLine).join("\n");
    expect(text).toBe("Haircut | 300 | 30 | hair cut, trim\nBridal makeup | 8000-15000");
    expect(parseItems(text)).toEqual(FRAMED.items);
  });

  it("read rupee signs, commas, 'to' ranges and blank lines as the call does", () => {
    const items = parseItems("Root canal | ₹3,000 to ₹6,000 | 90\n\n | 400\nFacial | ₹1,499 | 60 min | clean up");
    expect(items).toEqual([
      { name: "Root canal", price_inr: null, min_price_inr: 3000, max_price_inr: 6000, duration_mins: 90, synonyms: [] },
      { name: "Facial", price_inr: 1499, min_price_inr: null, max_price_inr: null, duration_mins: 60, synonyms: ["clean up"] },
    ]);
  });
});

describe("opening hours", () => {
  it("write one line per set of days, with a break on the same line, and read back the same", () => {
    const text = hoursText(FRAMED.hours);
    expect(text).toBe("Tue-Sat | 10:00-13:00, 16:00-21:00\nSun | 10:00-14:00");
    expect(parseHours(text)).toEqual(FRAMED.hours);
    expect(hoursText([{ days: [...DAYS], opens: "09:00", closes: "18:00" }])).toBe("Every day | 09:00-18:00");
    expect(hoursText([{ days: ["mon", "tue", "wed", "fri", "sat", "sun"], opens: "09:00", closes: "18:00" }])).toBe(
      "Mon-Wed, Fri-Sun | 09:00-18:00",
    );
  });

  it("read the ways people type them, and skip closed days and unknown words", () => {
    const rows = parseHours(
      [
        "Weekdays 9am-8pm",
        "Sat & Sun | 10 to 2",
        "Monday | closed",
        "Sat-Mon | 7:30 - 9:00",
        "Someday | 9-5",
        "every day | 9 to 8",
      ].join("\n"),
    );
    expect(rows).toEqual([
      { days: ["mon", "tue", "wed", "thu", "fri"], opens: "09:00", closes: "20:00" },
      { days: ["sat", "sun"], opens: "10:00", closes: "14:00" },
      { days: ["mon", "sat", "sun"], opens: "07:30", closes: "09:00" },
      { days: [...DAYS], opens: "09:00", closes: "20:00" },
    ]);
  });
});

describe("a built employee", () => {
  it("fills the form and goes back to the model unchanged", () => {
    // toEqual skips the fields set to undefined: only the model's notes are left out.
    const notes = { test_questions: undefined, missing: undefined, changes: undefined };
    expect(toFramerInput(fromFramed(FRAMED))).toEqual({ ...FRAMED, ...notes });
  });

  it("gives the call only what the form says", () => {
    const payload = sandboxPayload(fromFramed(FRAMED));
    expect(payload.call_purpose).toBe("");
    expect(payload.supported_languages).toEqual(["te-IN"]);
    expect(payload.address).toBe("");
    expect(payload.offers_text).toBe("20% off facials on weekdays");
    expect(payload.policies_text).toBe("home_service | no\nupi_accepted | yes");
    expect(payload.hours).toEqual(FRAMED.hours);

    const unnamed = { ...presetEmployee("hi-IN"), brand_name: " ", persona_name: "", gender: "male" as const };
    const auto = sandboxPayload({ ...unnamed, language_mode: "AUTO" });
    expect(auto.brand_name).toBe("Test business");
    expect(auto.persona_name).toBe("Ravi");
    expect(auto.supported_languages).toEqual(["te-IN", "hi-IN", "en-IN"]);
    expect(auto.call_purpose).not.toBe("");
  });

  it("counts as unchanged when only spaces at the ends differ", () => {
    const employee = fromFramed(FRAMED);
    expect(sameEmployee(employee, { ...employee, persona_name: " Meena " })).toBe(true);
    expect(sameEmployee(employee, { ...employee, persona_name: "Meenakshi" })).toBe(false);
  });
});

describe("versions", () => {
  it("count up, and the newest is the one in use", () => {
    const first = saved("a", "2026-12-06T10:00:00.000Z");
    const second = addVersion(first, { ...version("Spoke slower"), how: "change" }, "2026-12-06T10:05:00.000Z");
    expect(second.versions.map((v) => v.number)).toEqual([1, 2]);
    expect(second.current).toBe(2);
    expect(second.updated).toBe("2026-12-06T10:05:00.000Z");
    expect(currentVersion(second).note).toBe("Spoke slower");
    expect(currentVersion({ ...second, current: 1 }).note).toBe("v1");
    expect(currentVersion({ ...second, current: 9 }).number).toBe(2);
  });

  it("stay in this browser, at most 30 employees and their last 40 versions, newest first", () => {
    const kept = new Map<string, string>();
    vi.stubGlobal("window", {
      localStorage: {
        getItem: (key: string) => kept.get(key) ?? null,
        setItem: (key: string, value: string) => void kept.set(key, value),
      },
    });
    const employees = Array.from({ length: 31 }, (_, n) =>
      saved(`e${n}`, `2026-12-${String(n % 28 + 1).padStart(2, "0")}T00:00:${String(n).padStart(2, "0")}.000Z`),
    );
    employees[30] = saved("e30", "2026-12-30T00:00:00.000Z", 45);

    expect(saveStore({ employees, active: "e30" })).toBe(true);
    const back = loadStore();
    expect(back.employees).toHaveLength(30);
    expect(back.employees[0]?.id).toBe("e30");
    expect(back.employees[0]?.versions.map((v) => v.number)).toEqual(Array.from({ length: 40 }, (_, n) => n + 6));
    expect(back.active).toBe("e30");

    expect(saveStore({ employees: employees.slice(0, 2), active: "gone" })).toBe(true);
    expect(loadStore().active).toBeNull();

    // A version kept before hours were lines had one opening time and its days.
    const shape: Record<string, unknown> = { ...fromFramed(FRAMED) };
    delete shape.hours_text;
    const old = saved("old", "2026-12-06T12:00:00.000Z");
    const oldVersion = (open_time: string, close_time: string) => ({
      ...old.versions[0]!,
      employee: { ...shape, open_time, close_time, open_days: ["mon", "sat"] },
    });
    kept.set(
      "arohha.voice-lab.employees.v1",
      JSON.stringify({ employees: [{ ...old, versions: [oldVersion("09:00", "20:00"), oldVersion("", "")] }], active: "old" }),
    );
    const [first, second] = loadStore().employees[0]!.versions;
    expect(first?.employee).toEqual({ ...shape, hours_text: "Mon, Sat | 09:00-20:00" });
    expect(second?.employee.hours_text).toBe("");

    kept.set("arohha.voice-lab.employees.v1", "{not json");
    expect(loadStore()).toEqual({ employees: [], active: null });
  });
});

it("the last test reads as Caller and Employee lines, without empty turns", () => {
  expect(
    testTranscript([
      { speaker: "agent", text: "నమస్కారం!" },
      { speaker: "caller", text: " Haircut ఎంత? " },
      { speaker: "agent", text: "  " },
    ]),
  ).toBe("Employee: నమస్కారం!\nCaller: Haircut ఎంత?");
});
