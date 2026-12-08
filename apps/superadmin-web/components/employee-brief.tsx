"use client";

import { Microphone, Plus, Sparkle, Stop, Trash } from "@phosphor-icons/react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { Badge, Notice, readJson } from "@/components/ui-client";
import { useDictation, type DictationLanguage } from "@/components/use-dictation";
import { language } from "@/lib/format";
import {
  addVersion,
  currentVersion,
  emptyStore,
  fromFramed,
  hoursText,
  LAB_ROLES,
  loadStore,
  parseHours,
  parseItems,
  sameEmployee,
  saveStore,
  toFramerInput,
  type FramedEmployee,
  type LabEmployee,
  type LabStore,
  type LabVersion,
  type SavedEmployee,
} from "@/lib/lab-employee";

/** The test the founder just had, for the model to read with a change request. */
export interface LastTest {
  label: string;
  text: string;
}

interface Framed {
  employee: FramedEmployee;
  model: string;
  ms: number | null;
}

type Box = "brief" | "change";

const SPEECH_LANGUAGES: { value: DictationLanguage; label: string }[] = [
  { value: "auto", label: "Any language" },
  { value: "te-IN", label: "Telugu" },
  { value: "hi-IN", label: "Hindi" },
  { value: "en-IN", label: "English" },
];

const BRIEF_EXAMPLE =
  "Example: Smile Dental in Vizag. Ravi calls patients whose cleaning is due. Polite, simple Telugu with " +
  "everyday English words like appointment. Cleaning ₹800, 45 minutes. Root canal ₹4000 to 6000. 20% off " +
  "cleaning till 31 December. Open 9 to 8, Monday to Saturday. Never push: if they are busy, offer to call back.";

function roleLabel(role: string): string {
  const label = LAB_ROLES.find((r) => r.value === role)?.label ?? role;
  return label.replace(/\s*\(.*\)$/, "");
}

function hoursSummary(employee: LabEmployee): string {
  const rows = parseHours(employee.hours_text);
  if (rows.length === 0) return "sample hours, 09:30 to 20:00 Mon to Sat";
  return `open ${hoursText(rows).replaceAll(" | ", " ").replaceAll("\n", "; ")}`;
}

function counted(count: number, one: string, many: string): string {
  return `${count} ${count === 1 ? one : many}`;
}

function stamp(at: string): string {
  return new Date(at).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

function newId(): string {
  return `emp-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 7)}`;
}

/**
 * The top of the Sandbox: the founder describes a test employee in their own words, typed or
 * spoken, and the model sets it up: persona, rules, opening line, services and prices. Changes are
 * asked for the same way, with the last test in view, and each result is kept as a version.
 */
export function EmployeeBrief({
  employee,
  disabled,
  lastTest,
  onUse,
}: {
  employee: LabEmployee;
  disabled: boolean;
  lastTest: LastTest | null;
  onUse: (employee: LabEmployee, questions: string[]) => void;
}) {
  const [store, setStore] = useState<LabStore>(emptyStore);
  const [loaded, setLoaded] = useState(false);
  const [storeFailed, setStoreFailed] = useState(false);
  const [brief, setBrief] = useState("");
  const [change, setChange] = useState("");
  const [useLast, setUseLast] = useState(true);
  const [working, setWorking] = useState<Box | null>(null);
  const [elapsed, setElapsed] = useState(0);
  const [took, setTook] = useState<number | null>(null);
  const [problem, setProblem] = useState<string | null>(null);
  const [target, setTarget] = useState<Box>("brief");
  const [speechLanguage, setSpeechLanguage] = useState<DictationLanguage>("auto");

  const active = useMemo(
    () => store.employees.find((saved) => saved.id === store.active) ?? null,
    [store],
  );
  const version = active ? currentVersion(active) : null;
  const edited = version !== null && !sameEmployee(version.employee, employee);

  // The page is first drawn on the server, which has no browser storage: read it once here.
  useEffect(() => {
    const kept = loadStore();
    setStore(kept);
    const last = kept.employees.find((saved) => saved.id === kept.active);
    if (last) {
      const inUse = currentVersion(last);
      setBrief(last.brief);
      onUse(inUse.employee, inUse.questions);
    }
    setLoaded(true);
    // Only on the first draw: onUse changes with every draw of the page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    if (loaded) setStoreFailed(!saveStore(store));
  }, [store, loaded]);

  useEffect(() => {
    if (working === null) return;
    const begun = Date.now();
    setElapsed(0);
    const timer = setInterval(() => setElapsed(Math.round((Date.now() - begun) / 1000)), 500);
    return () => clearInterval(timer);
  }, [working]);

  const heard = useCallback(
    (text: string) => {
      const add = (box: string) => (box.trim() ? `${box.trimEnd()} ${text}` : text);
      if (target === "brief") setBrief(add);
      else setChange(add);
    },
    [target],
  );
  const dictation = useDictation(heard);
  const listening = dictation.state !== "idle";
  const busy = disabled || working !== null;

  const keep = useCallback((saved: SavedEmployee) => {
    setStore((current) => ({
      employees: [saved, ...current.employees.filter((other) => other.id !== saved.id)],
      active: saved.id,
    }));
  }, []);

  const use = useCallback(
    (picked: LabVersion) => {
      onUse(picked.employee, picked.questions);
    },
    [onUse],
  );

  const ask = useCallback(async (body: object): Promise<FramedEmployee> => {
    const started = performance.now();
    const answer = await readJson<Framed>(
      await fetch("/api/lab/frame-employee", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify(body),
      }),
    );
    setTook((performance.now() - started) / 1000);
    return answer.employee;
  }, []);

  const build = useCallback(async () => {
    if (!brief.trim()) return;
    setWorking("brief");
    setProblem(null);
    try {
      const framed = await ask({ brief });
      const at = new Date().toISOString();
      const made: Omit<LabVersion, "number" | "at"> = {
        how: "brief",
        note: active ? "Built again from the brief" : "Built from the brief",
        employee: fromFramed(framed),
        questions: framed.test_questions,
        missing: framed.missing,
      };
      const saved: SavedEmployee = active
        ? addVersion({ ...active, brief }, made, at)
        : { id: newId(), brief, versions: [{ ...made, number: 1, at }], current: 1, updated: at };
      keep(saved);
      use(currentVersion(saved));
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The employee could not be set up.");
    } finally {
      setWorking(null);
    }
  }, [brief, active, ask, keep, use]);

  const makeChange = useCallback(async () => {
    if (!active || !version || !change.trim()) return;
    setWorking("change");
    setProblem(null);
    try {
      const framed = await ask({
        brief: active.brief,
        current: toFramerInput(employee),
        change,
        last_test: useLast && lastTest ? lastTest.text : "",
      });
      const saved = addVersion(active, {
        how: "change",
        note: framed.changes || change.trim(),
        employee: fromFramed(framed),
        questions: framed.test_questions.length > 0 ? framed.test_questions : version.questions,
        missing: framed.missing,
      });
      keep(saved);
      use(currentVersion(saved));
      setChange("");
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "The change could not be made.");
    } finally {
      setWorking(null);
    }
  }, [active, version, change, employee, useLast, lastTest, ask, keep, use]);

  const keepEdits = useCallback(() => {
    if (!active || !version) return;
    const saved = addVersion(active, {
      how: "edits",
      note: "Your edits in the fields",
      employee,
      questions: version.questions,
      missing: version.missing,
    });
    keep(saved);
  }, [active, version, employee, keep]);

  const restore = useCallback(
    (number: number) => {
      if (!active) return;
      const saved = { ...active, current: number, updated: new Date().toISOString() };
      keep(saved);
      use(currentVersion(saved));
    },
    [active, keep, use],
  );

  const pick = useCallback(
    (id: string) => {
      const saved = store.employees.find((other) => other.id === id);
      setChange("");
      setProblem(null);
      if (!saved) {
        setStore((current) => ({ ...current, active: null }));
        setBrief("");
        return;
      }
      setStore((current) => ({ ...current, active: saved.id }));
      setBrief(saved.brief);
      use(currentVersion(saved));
    },
    [store.employees, use],
  );

  const forget = useCallback(() => {
    if (!active) return;
    const name = version?.employee.persona_name ?? "this employee";
    if (!window.confirm(`Forget ${name} and all ${active.versions.length} versions? This cannot be undone.`)) return;
    setStore((current) => ({ employees: current.employees.filter((other) => other.id !== active.id), active: null }));
    setBrief("");
    setChange("");
  }, [active, version]);

  const micFor = (box: Box) => {
    const mine = listening && target === box;
    if (mine) {
      return (
        <button
          type="button"
          className="btn btn-danger"
          onClick={() => void dictation.stop()}
          disabled={dictation.state === "finishing"}
        >
          <Stop size={15} weight="fill" />
          {dictation.state === "finishing" ? "Finishing" : "Stop"}
        </button>
      );
    }
    return (
      <button
        type="button"
        className="btn"
        disabled={busy || listening}
        onClick={() => {
          setTarget(box);
          void dictation.start(speechLanguage);
        }}
      >
        <Microphone size={15} weight="fill" />
        Speak
      </button>
    );
  };

  const hearingFor = (box: Box) => {
    if (!listening || target !== box) return null;
    return (
      <div className="brief-hearing" aria-live="polite">
        <span className="listening-dot" aria-hidden="true" />
        {dictation.state === "starting" ? (
          <span>Starting the microphone…</span>
        ) : dictation.state === "finishing" ? (
          <span>Writing down your last sentence…</span>
        ) : dictation.partial ? (
          <em lang="und">{dictation.partial}</em>
        ) : (
          <span>Listening. Speak naturally; each sentence appears when you pause.</span>
        )}
      </div>
    );
  };

  const shown = version?.employee ?? null;
  const itemCount = shown ? parseItems(shown.items_text).length : 0;
  const offerCount = shown ? shown.offers_text.split("\n").filter((line) => line.trim()).length : 0;

  return (
    // Across both columns of the Sandbox's grid, above the form and the call.
    <section className="panel" aria-labelledby="brief-title" style={{ gridColumn: "1 / -1" }}>
      <div className="panel-head" style={{ flexWrap: "wrap" }}>
        <h2 id="brief-title">Describe the employee</h2>
        <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
          {store.employees.length > 0 ? (
            <select
              className="select"
              aria-label="Employees kept in this browser"
              value={active?.id ?? ""}
              disabled={busy || listening}
              onChange={(event) => pick(event.target.value)}
              style={{ height: 32, maxWidth: 280 }}
            >
              <option value="">A new employee</option>
              {store.employees.map((saved) => {
                const inUse = currentVersion(saved).employee;
                return (
                  <option key={saved.id} value={saved.id}>
                    {inUse.persona_name} · {inUse.brand_name} ({counted(saved.versions.length, "version", "versions")})
                  </option>
                );
              })}
            </select>
          ) : null}
          {active ? (
            <>
              <button type="button" className="btn btn-small" disabled={busy || listening} onClick={() => pick("")}>
                <Plus size={14} />
                New employee
              </button>
              <button
                type="button"
                className="btn btn-small btn-quiet"
                disabled={busy || listening}
                onClick={forget}
                aria-label="Forget this employee"
                title="Forget this employee"
              >
                <Trash size={14} />
              </button>
            </>
          ) : null}
        </div>
      </div>

      <div className="panel-body brief-grid">
        <div className="stack">
          <p className="muted" style={{ maxWidth: "72ch" }}>
            Say or type it in your own words: the business, the employee&apos;s job and why it calls, how it should
            talk, and the services and prices. Made-up details are fine. Prices, hours, offers and the address are taken
            only from what you say; nothing is filled in for you.
          </p>
          <div className="field">
            <label htmlFor="brief-text">Brief</label>
            <textarea
              id="brief-text"
              className="textarea"
              rows={7}
              value={brief}
              disabled={busy}
              placeholder={BRIEF_EXAMPLE}
              onChange={(event) => setBrief(event.target.value)}
            />
            {hearingFor("brief")}
          </div>
          <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
            {micFor("brief")}
            <select
              className="select"
              aria-label="Language you will speak"
              value={speechLanguage}
              disabled={listening}
              onChange={(event) => setSpeechLanguage(event.target.value as DictationLanguage)}
              style={{ height: 32, width: "auto" }}
            >
              {SPEECH_LANGUAGES.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || listening || !brief.trim()}
              onClick={() => void build()}
            >
              <Sparkle size={15} weight="fill" />
              {working === "brief"
                ? `Building… ${elapsed} s`
                : active
                  ? "Build again from the brief"
                  : "Build the employee"}
            </button>
          </div>
          {dictation.problem ? <Notice>{dictation.problem}</Notice> : null}
          {problem ? <Notice>{problem}</Notice> : null}
          {storeFailed ? (
            <Notice tone="warn">This browser would not keep the employee. It works until you leave the page.</Notice>
          ) : null}
        </div>

        <div className="stack">
          {active && version && shown ? (
            <>
              <div className="employee-card">
                <div className="row" style={{ justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
                  <span>
                    <strong>Version {version.number}</strong>
                    <span className="faint"> · {stamp(version.at)}</span>
                  </span>
                  {took !== null && working === null ? (
                    <span className="faint">Model took {took.toFixed(1)} s</span>
                  ) : null}
                </div>
                <p className="muted">{version.note}</p>
                <p>
                  <strong>{shown.persona_name}</strong> · {roleLabel(shown.agent_role)} ·{" "}
                  {language(shown.primary_language)}
                  {shown.language_mode === "AUTO" ? ", follows the caller" : ""} · {shown.gender} voice
                </p>
                <p>
                  {shown.brand_name}
                  {shown.business_type ? <span className="faint"> ({shown.business_type})</span> : null}
                </p>
                <p lang={shown.primary_language}>
                  <span className="faint">Opening line: </span>
                  {shown.custom_greeting || "the standard greeting"}
                </p>
                <p className="muted">
                  {counted(itemCount, "priced service", "priced services")} ·{" "}
                  {counted(offerCount, "offer", "offers")} · {hoursSummary(shown)} ·{" "}
                  {shown.address ? "address given" : "no address"}
                </p>
                {version.missing.length > 0 ? (
                  <div className="stack" style={{ gap: 6 }}>
                    <span className="faint">
                      Not in your brief, so the employee offers to find out
                      {parseHours(shown.hours_text).length === 0 ? " (without hours it uses the sample week)" : ""}.
                      Add them as a change below:
                    </span>
                    <div className="missing-list">
                      {version.missing.map((note) => (
                        <Badge key={note} tone="warn">
                          {note}
                        </Badge>
                      ))}
                    </div>
                  </div>
                ) : null}
                {active.versions.length > 1 ? (
                  <div className="version-chips" role="group" aria-label="Versions">
                    {active.versions.map((kept) => (
                      <button
                        key={kept.number}
                        type="button"
                        aria-pressed={kept.number === version.number}
                        disabled={busy || listening}
                        title={kept.note}
                        onClick={() => restore(kept.number)}
                      >
                        v{kept.number}
                      </button>
                    ))}
                  </div>
                ) : null}
                {edited ? (
                  <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                    <span className="muted">You changed fields by hand.</span>
                    <button type="button" className="btn btn-small" disabled={busy} onClick={keepEdits}>
                      Keep them as version {Math.max(...active.versions.map((kept) => kept.number)) + 1}
                    </button>
                  </div>
                ) : null}
              </div>

              <div className="field">
                <label htmlFor="brief-change">What should change?</label>
                <textarea
                  id="brief-change"
                  className="textarea"
                  rows={3}
                  value={change}
                  disabled={busy}
                  placeholder="Example: She talks too much before asking for a slot. Ask for the day first, and add Sunday 10 to 2."
                  onChange={(event) => setChange(event.target.value)}
                />
                {hearingFor("change")}
              </div>
              {lastTest ? (
                <label className="check" style={{ fontSize: 13 }}>
                  <input
                    type="checkbox"
                    checked={useLast}
                    disabled={busy}
                    onChange={(event) => setUseLast(event.target.checked)}
                  />
                  Let the model read the last test ({lastTest.label})
                </label>
              ) : null}
              <div className="row" style={{ gap: 8, flexWrap: "wrap" }}>
                {micFor("change")}
                <button
                  type="button"
                  className="btn btn-primary"
                  disabled={busy || listening || !change.trim()}
                  onClick={() => void makeChange()}
                >
                  <Sparkle size={15} weight="fill" />
                  {working === "change" ? `Changing… ${elapsed} s` : "Make the change"}
                </button>
              </div>
            </>
          ) : (
            <div className="employee-card">
              <p>
                <strong>How testing works</strong>
              </p>
              <p className="muted">
                Build the employee, then talk to it on a browser call, chat with it, or have it ring a phone, below. Say
                what should change, build again, and test again. Every version is kept in this browser, so you can go
                back to any of them.
              </p>
            </div>
          )}
        </div>
      </div>
    </section>
  );
}
