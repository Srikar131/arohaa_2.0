# Task briefs

Every task has one owner and a written brief here: goal, documents and contracts to read, paths it may change, acceptance tests.

## Rules for every vendor-check brief (P0-V*)

**Output format.** One markdown file at the path the brief names. Start with a short plain-language summary, then one entry per question:

- **Claim or question**, with document and line where it comes from.
- **What the official source says**, quoting the exact words where it matters.
- **Source URL and date checked.**
- **Verdict:** `CONFIRMED`, `REFUTED`, `CHANGED` (true once, different now), or `UNVERIFIABLE` (say why).
- **Impact on the specs**, and a **proposed ruling** the Chief Architect can record.

**Sources.** Use official vendor, regulator or government sources. A blog, forum or news article may only point you to an official source, and must be labelled if nothing official exists. Do not rely on memory. Today's date is 2026-11-08.

**Honesty.** If a page cannot be fetched or does not say, mark it `UNVERIFIABLE` and say what you tried. Never guess, and never fill a gap with what a vendor probably does. Separate "the vendor documents this" from "the vendor does not document this".

**Boundaries.** Read-only web research. No account creation, no signing in, no credentials, no paid actions, no contact forms. Write only the output file your brief names. Commit it in your worktree with a clear message and no AI attribution.
