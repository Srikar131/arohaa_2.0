"use client";

import { useMemo, useState } from "react";

import { Badge } from "@/components/ui-client";
import type { PlanVoiceMenuEntry, TtsEngineOption } from "@/lib/types";

const LANGS = ["te-IN", "hi-IN", "en-IN"] as const;
const LANG_NAMES: Record<string, string> = { "te-IN": "Telugu", "hi-IN": "Hindi", "en-IN": "English" };
const SHOWN_AT_ONCE = 80;
// The most voices one plan may offer; the gateway refuses a longer list.
const MENU_LIMIT = 200;

interface CatalogueVoice extends PlanVoiceMenuEntry {
  engineLabel: string;
  india: boolean;
}

function capital(word: string): string {
  return word.charAt(0).toUpperCase() + word.slice(1);
}

function genderOf(note: string): string {
  const text = note.trim().toLowerCase();
  if (text.startsWith("female") || text.startsWith("feminine")) return "female";
  if (text.startsWith("male") || text.startsWith("masculine")) return "male";
  return "";
}

function keyOf(voice: { engine: string; id: string }): string {
  return `${voice.engine}:${voice.id}`;
}

function entryOf(voice: CatalogueVoice): PlanVoiceMenuEntry {
  return {
    engine: voice.engine,
    id: voice.id,
    name: voice.name,
    style: voice.style,
    gender: voice.gender,
    languages: voice.languages,
    clone: voice.clone,
  };
}

function languageList(codes: string[]): string {
  const names = codes.map((code) => LANG_NAMES[code] ?? code);
  return names.length > 1 ? `${names.slice(0, -1).join(", ")} or ${names.slice(-1).join("")}` : names.join("");
}

/** Every voice the worker offers, once per engine, with the languages it is listed under. */
function catalogue(engines: TtsEngineOption[]): CatalogueVoice[] {
  const voices = new Map<string, CatalogueVoice>();
  for (const engine of engines) {
    if (!engine.available) continue;
    for (const lang of LANGS) {
      for (const voice of engine.voices[lang] ?? []) {
        const key = `${engine.id}:${voice.id}`;
        let entry = voices.get(key);
        if (!entry) {
          // A Bulbul v4 id names the voice and its style: kavitha_te_conversation.
          const parts = engine.id === "sarvam" ? voice.id.split("_") : [];
          entry = {
            engine: engine.id,
            id: voice.id,
            name: parts.length > 2 ? capital(parts[0] ?? voice.id) : voice.name,
            style: parts.length > 2 ? parts.slice(2).map(capital).join(" ") : "",
            gender: genderOf(voice.note),
            languages: [],
            clone: voice.note === "your clone",
            engineLabel: engine.label,
            india: engine.india,
          };
          voices.set(key, entry);
        }
        if (!entry.languages.includes(lang)) entry.languages.push(lang);
      }
    }
  }
  return [...voices.values()];
}

/**
 * The voices businesses on a plan may pick for their AI employees. The form saves the list as
 * JSON in `voice_menu`; an empty list gives them the default India-hosted Sarvam voices.
 */
export function PlanVoiceMenu({
  engines,
  initial,
}: {
  engines: TtsEngineOption[];
  initial: PlanVoiceMenuEntry[];
}) {
  const all = useMemo(() => catalogue(engines), [engines]);
  const [chosen, setChosen] = useState<PlanVoiceMenuEntry[]>(initial);
  const [query, setQuery] = useState("");
  const [engine, setEngine] = useState("all");
  const [lang, setLang] = useState("all");
  const [gender, setGender] = useState("all");

  const chosenKeys = new Set(chosen.map(keyOf));
  const needle = query.trim().toLowerCase();
  const matches = all.filter(
    (v) =>
      (engine === "all" || v.engine === engine) &&
      (lang === "all" || v.languages.includes(lang)) &&
      (gender === "all" || v.gender === gender) &&
      (!needle || `${v.name} ${v.style ?? ""} ${v.id}`.toLowerCase().includes(needle)),
  );
  const labels = new Map(all.map((v) => [keyOf(v), v]));
  const toAdd = matches.filter((v) => !chosenKeys.has(keyOf(v)));
  const toRemove = matches.filter((v) => chosenKeys.has(keyOf(v)));
  const roomLeft = MENU_LIMIT - chosen.length;

  function toggle(voice: CatalogueVoice) {
    const key = keyOf(voice);
    if (chosenKeys.has(key)) {
      setChosen(chosen.filter((v) => keyOf(v) !== key));
      return;
    }
    setChosen([...chosen, entryOf(voice)]);
  }

  function addMatches() {
    setChosen([...chosen, ...toAdd.map(entryOf)]);
  }

  function removeMatches() {
    const dropped = new Set(toRemove.map(keyOf));
    setChosen(chosen.filter((v) => !dropped.has(keyOf(v))));
  }

  const clonesChosen = chosen.filter((v) => v.clone).length;
  const outsideChosen = chosen.filter((v) => labels.get(keyOf(v))?.india === false).length;
  const perLanguage = LANGS.map((code) => ({
    code,
    count: chosen.filter((v) => v.languages.includes(code)).length,
  }));
  const missing = perLanguage.filter((entry) => entry.count === 0).map((entry) => entry.code);

  return (
    <div className="stack" style={{ gap: 10 }}>
      <input type="hidden" name="voice_menu" value={JSON.stringify(chosen)} />
      <div className="row" style={{ justifyContent: "space-between", alignItems: "baseline" }}>
        <div>
          <h3 style={{ fontSize: 14, fontWeight: 620 }}>Voices businesses on this plan can pick</h3>
          <div className="muted" style={{ fontSize: 13 }}>
            {chosen.length === 0
              ? "None ticked: businesses on this plan get the standard India-hosted Sarvam voices. Tick voices to offer only those instead."
              : `${chosen.length} ticked. Businesses on this plan can pick only these, and see each by name, gender and language, never the engine.`}
          </div>
        </div>
        {chosen.length > 0 ? (
          <button type="button" className="btn btn-small" onClick={() => setChosen([])}>
            Clear list
          </button>
        ) : null}
      </div>

      {chosen.length > 0 ? (
        <>
          <p className="muted" style={{ fontSize: 13 }}>
            Voices per language:{" "}
            {perLanguage.map((entry) => `${LANG_NAMES[entry.code]} ${entry.count}`).join(" · ")}. An
            employee sees only the voices that speak its first language.
          </p>
          <div className="row" style={{ gap: 6, flexWrap: "wrap" }}>
            {chosen.map((v) => {
              const known = labels.get(keyOf(v));
              return (
                <button
                  key={keyOf(v)}
                  type="button"
                  className="btn btn-small"
                  title={`Remove ${v.name} (${known?.engineLabel ?? v.engine})`}
                  onClick={() => setChosen(chosen.filter((c) => !(c.engine === v.engine && c.id === v.id)))}
                >
                  {v.name}
                  {v.style ? ` · ${v.style}` : ""}
                  <span className="muted"> · {known?.engineLabel ?? v.engine}</span> ✕
                </button>
              );
            })}
          </div>
        </>
      ) : null}
      {chosen.length > 0 && missing.length > 0 ? (
        <p className="notice" data-tone="warn">
          <span>
            No {languageList(missing)} voice is ticked. An employee whose first language is{" "}
            {missing.length === 1 ? "that" : "one of these"} would have no voice to pick.
          </span>
        </p>
      ) : null}
      {clonesChosen > 0 ? (
        <p className="notice" data-tone="warn">
          <span>
            {clonesChosen === 1 ? "A cloned voice is" : `${clonesChosen} cloned voices are`} on this list. Every
            business on this plan could use {clonesChosen === 1 ? "it" : "them"}: put a business&apos;s own clone
            on a plan only that business uses.
          </span>
        </p>
      ) : null}
      {outsideChosen > 0 ? (
        <p className="muted" style={{ fontSize: 13 }}>
          {outsideChosen} of these {outsideChosen === 1 ? "is" : "are"} hosted outside India; businesses see them
          marked &quot;Hosted outside India&quot;.
        </p>
      ) : null}

      <div className="filters">
        <div className="field" style={{ minWidth: 220 }}>
          <label htmlFor="voice_menu_search">Find a voice</label>
          <input
            id="voice_menu_search"
            className="input"
            placeholder="Name or style"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
        <div className="field">
          <label htmlFor="voice_menu_engine">Engine</label>
          <select id="voice_menu_engine" className="select" value={engine} onChange={(e) => setEngine(e.target.value)}>
            <option value="all">All engines</option>
            {engines
              .filter((e) => e.available)
              .map((e) => (
                <option key={e.id} value={e.id}>
                  {e.label}
                  {e.india ? "" : " (outside India)"}
                </option>
              ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="voice_menu_lang">Language</label>
          <select id="voice_menu_lang" className="select" value={lang} onChange={(e) => setLang(e.target.value)}>
            <option value="all">All</option>
            {LANGS.map((code) => (
              <option key={code} value={code}>
                {LANG_NAMES[code]}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label htmlFor="voice_menu_gender">Gender</label>
          <select id="voice_menu_gender" className="select" value={gender} onChange={(e) => setGender(e.target.value)}>
            <option value="all">All</option>
            <option value="female">Female</option>
            <option value="male">Male</option>
          </select>
        </div>
      </div>

      {all.length === 0 ? (
        <p className="muted">The voice worker did not answer, so its voices cannot be listed right now.</p>
      ) : (
        <>
          <div className="row" style={{ gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <span className="muted" style={{ fontSize: 13 }}>
              {matches.length === 1 ? "1 voice matches" : `${matches.length} voices match`} the search and
              filters.
            </span>
            {toAdd.length > 0 ? (
              <button
                type="button"
                className="btn btn-small"
                disabled={toAdd.length > roomLeft}
                title={
                  toAdd.length > roomLeft
                    ? `A plan can offer at most ${MENU_LIMIT} voices. Narrow the search or filters.`
                    : "Tick every voice that matches"
                }
                onClick={addMatches}
              >
                Tick all {toAdd.length}
              </button>
            ) : null}
            {toRemove.length > 0 ? (
              <button type="button" className="btn btn-small" onClick={removeMatches}>
                Untick all {toRemove.length}
              </button>
            ) : null}
            {toAdd.length > roomLeft ? (
              <span className="muted" style={{ fontSize: 13 }}>
                A plan can offer at most {MENU_LIMIT} voices; narrow the search or filters to tick these together.
              </span>
            ) : null}
          </div>
          <div className="table-wrap" style={{ maxHeight: 360, overflowY: "auto" }}>
            <table className="table">
              <thead>
                <tr>
                  <th style={{ width: 36 }} aria-label="On the list" />
                  <th>Voice</th>
                  <th>Gender</th>
                  <th>Listed for</th>
                  <th>Engine</th>
                </tr>
              </thead>
              <tbody>
                {matches.slice(0, SHOWN_AT_ONCE).map((v) => {
                  const key = keyOf(v);
                  return (
                    <tr key={key}>
                      <td>
                        <input
                          type="checkbox"
                          aria-label={`Offer ${v.name}`}
                          checked={chosenKeys.has(key)}
                          onChange={() => toggle(v)}
                        />
                      </td>
                      <td>
                        <strong>{v.name}</strong>
                        {v.style ? <span className="muted"> · {v.style}</span> : null}
                        {v.clone ? (
                          <>
                            {" "}
                            <Badge tone="warn">Clone</Badge>
                          </>
                        ) : null}
                        <div className="mono muted" style={{ fontSize: 11 }}>
                          {v.id}
                        </div>
                      </td>
                      <td>{v.gender ? capital(v.gender) : <span className="muted">Not known</span>}</td>
                      <td>{v.languages.map((code) => LANG_NAMES[code]).join(", ")}</td>
                      <td>
                        {v.engineLabel} {v.india ? null : <Badge tone="warn">Outside India</Badge>}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            {matches.length > SHOWN_AT_ONCE ? (
              <p className="muted" style={{ padding: "8px 12px", fontSize: 13 }}>
                Showing {SHOWN_AT_ONCE} of {matches.length}. Narrow the search to see the rest.
              </p>
            ) : null}
          </div>
        </>
      )}
    </div>
  );
}
