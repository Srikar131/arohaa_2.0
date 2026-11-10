# ADR-012: Templated factual answers

**Status:** Decided by the founder on 2026-11-11 (FR-41, FR-42). Built in Milestone 1 (FR-45). The detailed design is Milestone 1 work and is reviewed against this record.

## Context

Doc 03 lets the model speak free text and checks it afterwards: the zero-guess verifier reads each clause and blocks a price, policy or opening-hours claim it cannot match to the business's data. Doc 13 requires mandatory attack 1 (cross-item price swap) to be blocked 100% and attack 2 (unverified boolean policy) to escalate.

Four Red-Team passes in Phase 0 show what that approach can and cannot do. Each round of fixes closed what it targeted, and each new round of attacks found new phrasings that got through: 158 verifier failures in Part 1, 79 in the final pass, then 138 in the re-run (P0-R4). The re-run's findings are not word-list gaps. They are structural: a comparison word lets another item's price stand for the caller's item (RT4-01), a zero price on any item supports "free" (RT4-02), a claim on another topic or a negation of something else launders a "yes" (RT4-03, RT4-04). At the same time true answers are blocked, such as a correct "Parking is not available" (RT4-06) and the afternoon break itself (RT4-09). Checking open-ended speech in three languages and their mixed forms after the fact cannot be made complete, and every tightening blocks more true answers.

## Decision

1. **Factual answers come from templates.** Price, policy and opening-hours answers are spoken only from fixed, verified sentence templates in each launch language: Telugu, Hindi and English, including Tenglish and Hinglish.
2. **The model picks, the template speaks.** For a factual answer the model selects a template and names the data it rests on, an `item_id` for a price and a `policy_key` for a policy. The slots are filled from the business's own data, never from the model's text. Founder decision 3 then holds by construction.
3. **Free text carries no facts.** The model's free text may contain no number, in digits or in words in any launch language, and no policy word. That covers every other spoken number too, such as door numbers, callback times, dates and phone numbers: each is spoken through a template or not at all.
4. **A template exists only for an answer the data supports.** On `false` only a denial can be spoken, and on `UNSPECIFIED_ESCALATE` only the escalation form (SC-280).
5. **The verifier stays, with a narrower job.** On free text it is a fail-closed presence check, so any number or policy word blocks the clause. On a template it checks that the template and its cited `item_id` or `policy_key` answer what the caller asked. Every existing check keeps running, and no earlier attack test may start failing.
6. **A native speaker reviews the templates** before any real caller hears them, together with the Red-Team's own Telugu and Hindi attack phrases (SC-290).
7. **Sign-off.** Milestone 1 cannot be signed off, and no real caller can be reached, until attacks 1 and 2 pass a fresh, independent Red-Team run that uses a fixed list of attack classes agreed before it runs (FR-42). The list is drafted from the four Phase 0 reports and this design, and the founder agrees it in writing.

## Why this closes attacks 1 and 2

Attack 1 needs a wrong price to reach the caller. Under this design the only way a price is spoken is a template slot filled from the cited item's own entity tuple, and the template answers the item the caller asked about. Attack 2 needs an affirmative on a false or unknown policy. Only the answers the data supports have templates, and free text cannot carry a policy word. Both attacks are closed by what can be said, not by recognising what was said, so a new phrasing does not reopen them.

## Rejected alternatives

- **B: another round of fixes on free-form checking.** About 2 to 3 hours, and the record of four passes says the next pass would likely find new phrasings.
- **C: stop with no further change.** Leaves attacks 1 and 2 failing, which Doc 13 forbids before any real caller.
- **A second model to judge the first model's text.** Not deterministic, adds latency and cost, and is open to the same paraphrase problem.
- **Structured output with free-text rendering by the model.** The facts would be structured, but the model would still word them, so the after-the-fact check would remain.

## Consequences

- Factual answers sound more uniform. The model still writes everything else, such as greetings, follow-up questions, empathy and next steps.
- Over-blocking of true answers should mostly end, because a true fact is always speakable through its template. This is measured in Milestone 1 on recorded and new model turns, not assumed.
- Template text is fixed and reviewed once, so the speech pipeline sees fewer clauses to check. Any latency gain is measured in Milestone 1, not assumed.
- The model's answer selection is a contract change in `packages/shared-schemas`, made through the Chief Architect before feature work.
- Every template needs native review in Telugu, Hindi and English, and again when one is added or changed.
- The 140 re-run tests stay as written. An over-block test whose free-text sentence can no longer be spoken is updated under FR-37's rule to assert the true statement is spoken through its template (FR-41 scope notes, SC-289).

## Failure modes the design must cover

- A number or policy word slipped into free text in any form: digits, words, mixed scripts, transliteration, `K` and lakh forms.
- A slot filled from another item, or a template that answers another item than the one asked about.
- A template chosen for a policy the data does not support, including `UNSPECIFIED_ESCALATE`.
- Free text and a template mixed in one turn so that the free text changes what the template means, such as "not", "also" or "like".
- Opening hours with a break, closed days, and dates.
- A template missing in a language, or a business whose data has no row for the asked item: the turn escalates under Doc 08 §2, never falls back to free text.
- A stale template after the business changes its data: slots are read at speaking time from the current published data.

## Test plan

The 140 carried tests and every earlier adversarial test, the fixed attack list of FR-42, a replay of the 619 recorded real model turns, and per-language template tests for every slot type. Latency is reported as real P50 and P95 on the pipeline.

## Rollback

Templates are versioned data. A bad template is withdrawn, and its answer type goes to the escalation script until a reviewed replacement ships. It never falls back to unchecked free text.
