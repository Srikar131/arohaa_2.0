# P0-R1: Red-Team review of Phase 0, Part 1 (everything that needs no Docker)

**Owner:** Role 10 (Red-Team Reviewer)
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\agent-a71b5073c78102e88`, branch `worktree-agent-a71b5073c78102e88`, at current `main`. Work only there.
**Read:** Docs 01 to 13 and `engineering/spec-corrections.md`, which overrides them wherever an entry is approved. Doc 13, `CLAUDE.md` and `.claude/` are not in git: read them from `D:\arohaa 2.0 ai`.
**May change:** `tests/adversarial/`, `tests/integration/`, `engineering/red-team/`
**May not change:** anything else. You write no feature code and you fix nothing you find.
**Spending:** none. No real vendor calls.

## Goal

Try to break what Phase 0 built, from the specifications and the code. Decide pass or block for Part 1. The authors' reasoning is deliberately not given to you. Status files, measurement write-ups, design notes and the founder review package are claims to attack, not facts to rely on.

## Scope of Part 1

Everything that can be attacked without Docker:

1. **Zero-Guess Verifier** (`apps/voice-orchestrator/pipeline/`), against Doc 03, Doc 13 and the related corrections. Mandatory attack 1 (cross-item price swap, must block 100%) and mandatory attack 2 (unverified boolean policy). The verifier gap attacks in your role file: operating hours, numbers spoken as words in every launch language, prices inside a range, durations, dates, addresses, callback times, restricted words in every launch language. Test the other direction as well: a true, supported sentence that gets blocked is a defect too, because every wrong block sends a caller to a human.
2. **Mandatory attack 4, data residency, as a static audit.** Every network rule, endpoint, region and failover URL in code, configuration and Terraform. Cartesia only inside its scoped exception.
3. **Mandatory attack 5, mock audit.** List every service behind `MOCK_PROVIDER_NOT_FOR_PROD`, and try to get a mock past the production gate.
4. **Contracts.** The frozen schemas and the lock: can a contract change without CI failing?
5. **Stubs and false claims.** Any stub, placeholder, TODO or fake success response. Any claim of done without evidence.
6. **The numbers the founder will read.** Recompute the figures in `engineering/cost-model.md`, `engineering/measurements.md` and the draft at `D:\arohaa 2.0 ai\engineering\founder-review-package.md` from the raw data in `engineering/spikes/*/results/` and `engineering/spikes/spend-ledger.csv`. Report any number that does not match, and any measured result left out because it looks bad.

## Not in Part 1

These need the Docker stack and come in Part 2, after the remaining work is merged: mandatory attack 3 (wallet race on real Redis), tenant isolation and the erasure proof on real PostgreSQL, the full stack run, and the final sign-off. You may read that code now and report what you see, but do not start Docker.

## Earlier interrupted pass

An earlier review pass was cut off by a usage limit before it wrote any report. Its attack tests are untracked in `tests/adversarial/` and its raw output is in `.rt-out/`. Nobody has checked them. Keep, change or delete them as you judge right. A failing test is not a finding until you have tied it to a specific requirement.

## How findings must be written

Each finding has:

- **Severity:** BLOCKER, MAJOR or MINOR.
- **Requirement:** document and line, or SC number. If you cannot cite one, say so and classify it as a spec gap.
- **Class:** DEFECT (the code breaks a stated requirement), SPEC GAP (the documents are silent and someone must rule) or TEST ERROR (the attack was wrong; list these separately so they are not lost).
- **Evidence:** the exact input, the actual output, and the command that reproduces it.

Also state, plainly and with counts, what you attacked and could not break.

## Machine limits

This computer has 8 GB of RAM and about 700 MB free right now. Docker is off and must stay off. Run one Python process at a time. Do not run mypy, builds, or whole-repository test runs.

Run attacks from the worktree root with the main checkout's environment:

`"D:/arohaa 2.0 ai/.venv/Scripts/python.exe" -m pytest tests/adversarial -q -p no:cacheprovider`

Check it works before relying on it, and say so if it does not.

## Deliverables

1. Attack tests in `tests/adversarial/`, each traceable to a requirement. Tests that show a real defect stay failing; do not mark them as expected failures.
2. Report at `engineering/red-team/P0-part1-report.md`, plain language first, then the findings, then the mock list and the numbers check.
3. A verdict: PASS or BLOCK for Part 1, and what would change it.

## Acceptance tests (paste real output)

1. Pytest output for the whole adversarial suite, with counts.
2. Mandatory attacks 1, 2, 4 and 5, each with an explicit result.
3. The numbers check: each figure, its source, and whether it matches.

Commit your tests and report to your branch in small commits with clear messages and no AI attribution. Do not commit `.rt-out/`. Do not merge to `main`.
