/**
 * The Voice Lab's test employee.
 *
 * The Sandbox form holds a `LabEmployee`. The worker's /lab/frame-employee turns the founder's free
 * brief into a `FramedEmployee`, and changes one on request. Every built or changed employee is kept
 * as a numbered version in this browser's storage, so testing can go on across visits and any
 * version can be brought back.
 */

export type LabLanguage = "te-IN" | "hi-IN" | "en-IN";
export type LabGender = "female" | "male";
export type LabLanguageMode = "STRICT" | "AUTO";

export const LAB_LANGUAGES: readonly LabLanguage[] = ["te-IN", "hi-IN", "en-IN"];
export const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"] as const;
export const DAY_LABEL: Record<string, string> = {
  mon: "Mon",
  tue: "Tue",
  wed: "Wed",
  thu: "Thu",
  fri: "Fri",
  sat: "Sat",
  sun: "Sun",
};

/** The call types, in the Business Portal's words. All but the receptionist place the call. */
export const LAB_ROLES: { value: string; label: string }[] = [
  { value: "OUTBOUND_SALES", label: "Campaign caller (the agent calls)" },
  { value: "SPEED_TO_LEAD", label: "Instant lead caller (the agent calls)" },
  { value: "FOLLOW_UP", label: "Follow-up specialist (the agent calls)" },
  { value: "APPOINTMENT_REMINDER", label: "Appointment reminders (the agent calls)" },
  { value: "FEEDBACK_RECOVERY", label: "Feedback and recovery (the agent calls)" },
  { value: "INBOUND_RECEPTIONIST", label: "24/7 receptionist (the customer calls in)" },
];

/** The server's standard Bulbul voices, by the employee's gender: the voices a refused voice falls back to. */
export const STANDARD_VOICES: Record<LabGender, Record<LabLanguage, string>> = {
  female: {
    "te-IN": "kavitha_te_conversation",
    "hi-IN": "simran_hi_conversation",
    "en-IN": "simran_en_conversation",
  },
  male: { "te-IN": "tarun_te_narration", "hi-IN": "aditya_hi_sales", "en-IN": "dev_en_conversational" },
};

/** The employee as the Sandbox form holds it. Lists are kept as the text the form shows. */
export interface LabEmployee {
  brand_name: string;
  business_type: string;
  persona_name: string;
  gender: LabGender;
  agent_role: string;
  primary_language: LabLanguage;
  language_mode: LabLanguageMode;
  /** Who the employee is: manner, warmth, how they talk. */
  persona_description: string;
  /** Why the employee calls, for the roles that place the call. */
  call_purpose: string;
  /** How it speaks and what it does, one rule per line. */
  system_instructions: string;
  /** The first words of the call. Empty means the standard greeting. */
  custom_greeting: string;
  /** One line each. */
  about: string;
  /** "name | rupees (or low-high) | minutes | synonyms", one item per line. */
  items_text: string;
  /** "key | yes or no", one per line. */
  policies_text: string;
  /** One offer per line. */
  offers_text: string;
  /** Empty means the employee does not know the address. */
  address: string;
  /**
   * "Mon-Sat | 09:00-20:00", one line per set of days, with "10:00-13:00, 17:00-21:00" for a break.
   * A day on no line is closed. Empty means the sample hours: 09:30 to 20:00, Monday to Saturday.
   */
  hours_text: string;
}

/** One opening-hours range and the days it covers. */
export interface HoursRow {
  days: string[];
  opens: string;
  closes: string;
}

export interface FramedItem {
  name: string;
  price_inr: number | null;
  min_price_inr: number | null;
  max_price_inr: number | null;
  duration_mins: number | null;
  synonyms: string[];
}

/** The employee as /lab/frame-employee returns it. */
export interface FramedEmployee {
  brand_name: string;
  business_type: string;
  persona_name: string;
  gender: LabGender;
  agent_role: string;
  primary_language: LabLanguage;
  language_mode: LabLanguageMode;
  persona_description: string;
  call_purpose: string;
  system_instructions: string;
  custom_greeting: string;
  about_lines: string[];
  items: FramedItem[];
  offers: string[];
  policies: { key: string; value: boolean }[];
  address: string;
  hours: HoursRow[];
  /** Things a caller might say, for testing in chat. */
  test_questions: string[];
  /** Facts callers will likely ask about that the brief does not give. */
  missing: string[];
  /** What a change did, in one sentence. */
  changes: string;
}

/** One kept state of an employee. */
export interface LabVersion {
  number: number;
  at: string;
  how: "brief" | "change" | "edits";
  /** What changed: the model's sentence, or the founder's own request. */
  note: string;
  employee: LabEmployee;
  questions: string[];
  missing: string[];
}

/** An employee kept in this browser, with all its versions. */
export interface SavedEmployee {
  id: string;
  brief: string;
  versions: LabVersion[];
  /** The number of the version in use. */
  current: number;
  updated: string;
}

export interface LabStore {
  employees: SavedEmployee[];
  active: string | null;
}

interface Preset {
  brand: string;
  persona: string;
  who: string;
  purpose: string;
  about: string;
  prompt: string;
}

const PRESETS: Record<LabLanguage, Preset> = {
  "en-IN": {
    brand: "Arohha Health Clinic",
    persona: "Kavya",
    who: "Kavya runs the front desk at the clinic. She is warm and quick, knows every service and its price by heart, and talks like someone the patient already knows, not like a call centre.",
    purpose:
      "Call to remind them it is time for their yearly health check, tell them about the Complete Health Checkup (₹1499, about 60 minutes), and book a slot that suits them.",
    about: "We provide specialist medical care with transparent pricing and quick appointment booking.",
    prompt: "Answer consultation prices and clinic hours only from the verified items, and offer to book an appointment.",
  },
  "hi-IN": {
    brand: "आरोग्य हेल्थ क्लिनिक",
    persona: "काव्या",
    who: "काव्या क्लिनिक का front desk संभालती है। गर्मजोशी से और फुर्ती से बात करती है, हर service और उसकी कीमत उसे याद है, और वो call centre की तरह नहीं, एक जानी-पहचानी इंसान की तरह बात करती है।",
    purpose:
      "उन्हें याद दिलाने के लिए call करें कि उनके सालाना health checkup का समय हो गया है, Complete Health Checkup (₹1499, लगभग 60 मिनट) के बारे में बताएं, और उनकी सुविधा का slot book करें।",
    about: "हम पारदर्शी कीमतों और त्वरित अपॉइंटमेंट बुकिंग के साथ विशेषज्ञ स्वास्थ्य सेवाएं प्रदान करते हैं।",
    prompt:
      "हमेशा स्वाभाविक और विनम्र हिंदी (देवनागरी लिपि) में बात करें। केवल verified सेवाओं के दाम और समय बताएं और appointment book करने में मदद करें।",
  },
  "te-IN": {
    brand: "ఆరోహ హెల్త్ క్లినిక్",
    persona: "కావ్య",
    who: "కావ్య మా క్లినిక్ front desk చూసుకుంటుంది. ఆప్యాయంగా, చురుకుగా మాట్లాడుతుంది; ప్రతి service, దాని ధర ఆమెకు నోటికి వచ్చు. Call centre లాగా కాకుండా, బాగా తెలిసిన మనిషిలా మాట్లాడుతుంది.",
    purpose:
      "వాళ్ళ yearly health checkup టైమ్ వచ్చిందని గుర్తు చేయడానికి call చేయండి. Complete Health Checkup (₹1499, సుమారు 60 నిమిషాలు) గురించి చెప్పి, వాళ్ళకి వీలైన రోజు, టైమ్ కి slot book చేయండి.",
    about: "మేము పారదర్శకమైన ధరలు మరియు వేగవంతమైన అపాయింట్‌మెంట్ బుకింగ్‌తో నిపుణులైన వైద్య సేవలను అందిస్తాము.",
    prompt:
      "ఎల్లప్పుడూ సహజమైన తెలుగులో (తెలుగు లిపిలో మాత్రమే) మాట్లాడండి. ధృవీకరించిన సేవల ధరలు మరియు సమయాలు మాత్రమే చెప్పి, appointment బుక్ చేయడంలో సహాయం చేయండి.",
  },
};

/** The sample clinic the Sandbox opens with, in one language. */
export function presetEmployee(language: LabLanguage): LabEmployee {
  const preset = PRESETS[language];
  return {
    brand_name: preset.brand,
    business_type: "health clinic",
    persona_name: preset.persona,
    gender: "female",
    agent_role: "OUTBOUND_SALES",
    primary_language: language,
    language_mode: "STRICT",
    persona_description: preset.who,
    call_purpose: preset.purpose,
    system_instructions: preset.prompt,
    custom_greeting: "",
    about: preset.about,
    items_text: [
      "General Consultation | 500 | 30 | checkup, consultation, visit",
      "Dental Checkup | 800 | 45 | cleaning, scaling, polishing",
      "Complete Health Checkup | 1499 | 60 | blood panel, full checkup",
    ].join("\n"),
    policies_text: ["parking_available | yes", "home_visit | no", "upi_accepted | yes"].join("\n"),
    offers_text: "",
    address: "Road No 12, Banjara Hills, Hyderabad 500034",
    hours_text: "Mon-Sat | 09:30-20:00",
  };
}

function lines(text: string): string[] {
  return text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean);
}

// -- opening hours as the form writes them ------------------------------------------------------

type Day = (typeof DAYS)[number];

function dayOf(word: string): Day | null {
  const key = word.trim().toLowerCase().slice(0, 3);
  return DAYS.find((day) => day === key) ?? null;
}

/** "Mon-Sat", "Mon, Wed, Fri", "Sat-Mon", "weekdays", "every day" or nothing (every day). */
function parseDays(text: string): Day[] {
  const plain = text.trim().toLowerCase();
  if (!plain || /^(every ?day|daily|all days|all week|all)$/.test(plain)) return [...DAYS];
  const picked = new Set<Day>();
  for (const part of plain.split(/,|&|\band\b/)) {
    const word = part.trim();
    if (/^week ?days?$/.test(word)) ["mon", "tue", "wed", "thu", "fri"].forEach((day) => picked.add(day as Day));
    else if (/^week ?ends?$/.test(word)) ["sat", "sun"].forEach((day) => picked.add(day as Day));
    else {
      const [from, to] = word.split(/\s*(?:-|–|\bto\b)\s*/).map(dayOf);
      if (!from) continue;
      if (!to) {
        picked.add(from);
        continue;
      }
      // "Sat-Mon" runs over the weekend.
      for (let at = DAYS.indexOf(from); ; at = (at + 1) % 7) {
        picked.add(DAYS[at]!);
        if (DAYS[at] === to) break;
      }
    }
  }
  return DAYS.filter((day) => picked.has(day));
}

const WINDOW =
  /(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?\s*(?:-|–|to)\s*(\d{1,2})(?:[:.](\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)?/gi;

function minutesOf(hour: string, minute: string | undefined, half: string | undefined): number | null {
  let h = Number(hour);
  const m = minute === undefined ? 0 : Number(minute);
  const mark = half?.toLowerCase().replace(/\./g, "");
  if (mark === "pm" && h < 12) h += 12;
  if (mark === "am" && h === 12) h = 0;
  return h > 23 || m > 59 ? null : h * 60 + m;
}

function clockOf(minutes: number): string {
  return `${String(Math.floor(minutes / 60)).padStart(2, "0")}:${String(minutes % 60).padStart(2, "0")}`;
}

/** The times of one line: "09:00-20:00", "9am to 8pm", "10-1, 5-9". */
function windowsOf(text: string): [string, string][] {
  const windows: [string, string][] = [];
  for (const match of text.matchAll(WINDOW)) {
    const [, h1 = "", m1, half1, h2 = "", m2, half2] = match;
    const opens = minutesOf(h1, m1, half1);
    let closes = minutesOf(h2, m2, half2);
    if (opens === null || closes === null) continue;
    // "9 to 8" and "10 to 2" close in the afternoon or evening.
    if (closes <= opens && !half1 && !half2 && closes < 12 * 60) closes += 12 * 60;
    if (opens < closes) windows.push([clockOf(opens), clockOf(closes)]);
  }
  return windows;
}

/** The form's hours lines as ranges with their days. A line with no times, such as "Sun | closed", adds none. */
export function parseHours(text: string): HoursRow[] {
  return lines(text)
    .flatMap((line) => {
      const bar = line.indexOf("|");
      const digit = line.search(/\d/);
      if (digit === -1) return [];
      const days = parseDays(bar === -1 ? line.slice(0, digit) : line.slice(0, bar));
      if (days.length === 0) return [];
      return windowsOf(bar === -1 ? line.slice(digit) : line.slice(bar + 1)).map(([opens, closes]) => ({
        days,
        opens,
        closes,
      }));
    })
    .slice(0, 14);
}

function daysLabel(days: string[]): string {
  const open = DAYS.filter((day) => days.includes(day));
  if (open.length === 7) return "Every day";
  const runs: Day[][] = [];
  for (const day of open) {
    const run = runs[runs.length - 1];
    if (run && DAYS.indexOf(run[run.length - 1]!) + 1 === DAYS.indexOf(day)) run.push(day);
    else runs.push([day]);
  }
  return runs
    .map((run) =>
      run.length >= 3
        ? `${DAY_LABEL[run[0]!]}-${DAY_LABEL[run[run.length - 1]!]}`
        : run.map((day) => DAY_LABEL[day]).join(", "),
    )
    .join(", ");
}

/** Ranges with their days as the form's lines: one line per set of days. */
export function hoursText(rows: HoursRow[]): string {
  const byDays = new Map<string, HoursRow[]>();
  for (const row of rows) {
    const label = daysLabel(row.days);
    if (label) byDays.set(label, [...(byDays.get(label) ?? []), row]);
  }
  return [...byDays]
    .map(([label, group]) => `${label} | ${group.map((row) => `${row.opens}-${row.closes}`).join(", ")}`)
    .join("\n");
}

/** One item as a form line: "name | price | minutes | synonyms", without empty trailing fields. */
export function itemLine(item: FramedItem): string {
  const price =
    item.price_inr !== null
      ? String(item.price_inr)
      : item.min_price_inr !== null && item.max_price_inr !== null
        ? `${item.min_price_inr}-${item.max_price_inr}`
        : "";
  return [item.name, price, item.duration_mins === null ? "" : String(item.duration_mins), item.synonyms.join(", ")]
    .join(" | ")
    .replace(/(\s*\|\s*)+$/, "");
}

/** The form's item lines, read back the way the worker reads them. */
export function parseItems(text: string): FramedItem[] {
  return lines(text).flatMap((line) => {
    const [name = "", price = "", minutes = "", synonyms = ""] = line.split("|").map((part) => part.trim());
    if (!name) return [];
    const plain = price.replace(/,/g, "");
    const range = /^\D*(\d+)\s*(?:-|to)\s*\D*(\d+)\D*$/.exec(plain);
    const low = range ? Number(range[1]) : null;
    const high = range ? Number(range[2]) : null;
    const isRange = low !== null && high !== null && low < high;
    const digits = plain.replace(/\D/g, "");
    const duration = minutes.replace(/\D/g, "");
    return [
      {
        name,
        price_inr: isRange ? null : digits ? Number(digits) : 0,
        min_price_inr: isRange ? low : null,
        max_price_inr: isRange ? high : null,
        duration_mins: duration ? Number(duration) : null,
        synonyms: synonyms
          .split(",")
          .map((word) => word.trim())
          .filter(Boolean),
      },
    ];
  });
}

function parsePolicies(text: string): { key: string; value: boolean }[] {
  return lines(text).flatMap((line) => {
    const [key = "", value = "yes"] = line.split("|").map((part) => part.trim());
    return key ? [{ key, value: ["yes", "true", "1"].includes(value.toLowerCase()) }] : [];
  });
}

/** What the form gets from a built or changed employee. */
export function fromFramed(framed: FramedEmployee): LabEmployee {
  return {
    brand_name: framed.brand_name,
    business_type: framed.business_type,
    persona_name: framed.persona_name,
    gender: framed.gender,
    agent_role: framed.agent_role,
    primary_language: framed.primary_language,
    language_mode: framed.language_mode,
    persona_description: framed.persona_description,
    call_purpose: framed.call_purpose,
    system_instructions: framed.system_instructions,
    custom_greeting: framed.custom_greeting,
    about: framed.about_lines.join("\n"),
    items_text: framed.items.map(itemLine).join("\n"),
    policies_text: framed.policies.map((p) => `${p.key} | ${p.value ? "yes" : "no"}`).join("\n"),
    offers_text: framed.offers.join("\n"),
    address: framed.address,
    hours_text: hoursText(framed.hours),
  };
}

/** The employee as /lab/frame-employee reads the current one, when a change is asked for. */
export function toFramerInput(employee: LabEmployee): Omit<FramedEmployee, "test_questions" | "missing" | "changes"> {
  return {
    brand_name: employee.brand_name,
    business_type: employee.business_type,
    persona_name: employee.persona_name,
    gender: employee.gender,
    agent_role: employee.agent_role,
    primary_language: employee.primary_language,
    language_mode: employee.language_mode,
    persona_description: employee.persona_description,
    call_purpose: employee.call_purpose,
    system_instructions: employee.system_instructions,
    custom_greeting: employee.custom_greeting,
    about_lines: lines(employee.about),
    items: parseItems(employee.items_text),
    offers: lines(employee.offers_text),
    policies: parsePolicies(employee.policies_text),
    address: employee.address,
    hours: parseHours(employee.hours_text),
  };
}

/** The Sandbox call's `sandbox` field: what the worker's build_playground_facts reads. */
export function sandboxPayload(employee: LabEmployee) {
  const places = employee.agent_role !== "INBOUND_RECEPTIONIST";
  return {
    brand_name: employee.brand_name.trim() || "Test business",
    persona_name: employee.persona_name.trim() || (employee.gender === "male" ? "Ravi" : "Kavya"),
    persona_description: employee.persona_description.trim(),
    agent_role: employee.agent_role,
    call_purpose: places ? employee.call_purpose.trim() : "",
    primary_language: employee.primary_language,
    supported_languages: employee.language_mode === "STRICT" ? [employee.primary_language] : [...LAB_LANGUAGES],
    language_mode: employee.language_mode,
    about: employee.about.trim(),
    system_instructions: employee.system_instructions.trim(),
    custom_greeting: employee.custom_greeting.trim(),
    gender: employee.gender,
    items_text: employee.items_text,
    policies_text: employee.policies_text,
    offers_text: employee.offers_text,
    address: employee.address.trim(),
    hours: parseHours(employee.hours_text),
  };
}

/** Whether two employees say the same thing, ignoring spacing at the ends of fields. */
export function sameEmployee(a: LabEmployee, b: LabEmployee): boolean {
  return JSON.stringify(sandboxPayload(a)) === JSON.stringify(sandboxPayload(b));
}

// -- this browser's copy -------------------------------------------------------------------------

const STORE_KEY = "arohha.voice-lab.employees.v1";
const MAX_EMPLOYEES = 30;
const MAX_VERSIONS = 40;

export function emptyStore(): LabStore {
  return { employees: [], active: null };
}

/** An employee kept before hours became lines had one opening time and the days it held. */
type StoredEmployee = Omit<LabEmployee, "hours_text"> & {
  hours_text?: string;
  open_time?: string;
  close_time?: string;
  open_days?: string[];
};

function withHoursText(stored: StoredEmployee): LabEmployee {
  const { hours_text, open_time = "", close_time = "", open_days = [], ...rest } = stored;
  if (typeof hours_text === "string") return { ...rest, hours_text };
  const clock = /^\d{2}:\d{2}$/;
  const row =
    clock.test(open_time) && clock.test(close_time) && open_time < close_time
      ? [{ days: open_days.length > 0 ? open_days : [...DAYS], opens: open_time, closes: close_time }]
      : [];
  return { ...rest, hours_text: hoursText(row) };
}

/** The kept employees, or none when there are none or they cannot be read. */
export function loadStore(): LabStore {
  try {
    const raw = window.localStorage.getItem(STORE_KEY);
    if (!raw) return emptyStore();
    const parsed = JSON.parse(raw) as Partial<LabStore> | null;
    if (!parsed || !Array.isArray(parsed.employees)) return emptyStore();
    const employees = parsed.employees
      .filter(
        (e): e is SavedEmployee =>
          typeof e === "object" &&
          e !== null &&
          typeof e.id === "string" &&
          Array.isArray(e.versions) &&
          e.versions.length > 0,
      )
      .map((e) => ({
        ...e,
        versions: e.versions.map((v) => ({ ...v, employee: withHoursText(v.employee as StoredEmployee) })),
      }));
    const active = employees.some((e) => e.id === parsed.active) ? (parsed.active ?? null) : null;
    return { employees, active };
  } catch {
    return emptyStore();
  }
}

/** Keep the employees, newest first. Returns false when the browser would not store them. */
export function saveStore(store: LabStore): boolean {
  const employees = [...store.employees]
    .sort((a, b) => b.updated.localeCompare(a.updated))
    .slice(0, MAX_EMPLOYEES)
    .map((e) => ({ ...e, versions: e.versions.slice(-MAX_VERSIONS) }));
  try {
    window.localStorage.setItem(STORE_KEY, JSON.stringify({ employees, active: store.active }));
    return true;
  } catch {
    return false;
  }
}

/** The version in use, or the newest when the number is not found. */
export function currentVersion(saved: SavedEmployee): LabVersion {
  return saved.versions.find((v) => v.number === saved.current) ?? saved.versions[saved.versions.length - 1]!;
}

/** The saved employee with a new version added and put in use. */
export function addVersion(
  saved: SavedEmployee,
  version: Omit<LabVersion, "number" | "at">,
  at: string = new Date().toISOString(),
): SavedEmployee {
  const number = Math.max(0, ...saved.versions.map((v) => v.number)) + 1;
  return { ...saved, versions: [...saved.versions, { ...version, number, at }], current: number, updated: at };
}

/** The last test as plain lines, for the model to read when the founder asks for a change. */
export function testTranscript(lines: { speaker: "caller" | "agent"; text: string }[]): string {
  return lines
    .map((line) => `${line.speaker === "caller" ? "Caller" : "Employee"}: ${line.text.trim()}`)
    .filter((line) => !line.endsWith(": "))
    .join("\n");
}
