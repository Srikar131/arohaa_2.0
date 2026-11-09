# P0-R3: Final Red-Team pass on Phase 0

**Owner:** Role 10 (Red-Team Reviewer). A fresh, independent review.
**Worktree:** `D:\arohaa 2.0 ai\.claude\worktrees\r10-final`, branch `r10-final`, from `p0-integration`, which holds all Phase 0 fixes. Work only there.
**Read:** Docs 03, 05, 06, 10 and 13; `engineering/spec-corrections.md`, especially FR-19 to FR-33 and section I (SC-244 to SC-278), which override the documents; the two earlier reports, `engineering/red-team/P0-part1-report.md` and `P0-part2-report.md`, for what was found and what would change the verdict. Doc 13, `CLAUDE.md` and `.claude/` are not in git: read them from `D:\arohaa 2.0 ai`.
**May change:** `tests/adversarial/`, `tests/integration/`, `engineering/red-team/`
**May not change:** anything else. You write no feature code and fix nothing you find.
**Spending:** none. No real vendor calls.

## Goal

Decide whether Phase 0 can be signed off. Every finding from the two earlier parts has been worked on since. Do not take that on trust: confirm from the code that each is really closed, and look for what the fixes broke. The authors' reasoning is deliberately not given to you.

## Scope

1. **Every finding.** RT-01 to RT-24, RT2-01 to RT2-10, GAP-1 to GAP-6, SG-1 to SG-4, N-01 to N-09. Each is closed by the code or carried by a written ruling. A test that passes is not enough on its own: read the fix.
2. **Every ruling.** SC-244 to SC-278 and FR-31 are implemented as written, or the difference is a finding.
3. **Tests that the rulings changed.** `tests/adversarial/test_spec_gaps_characterisation.py` records old behaviour, and 17 of its cases now fail. Update them to the rulings where the new behaviour is what the ruling requires, and treat any that does not match as a finding.
4. **Three billing tests in `tests/adversarial/part2/test_billing_attacks.py` still fail:** `test_rebuild_never_overstates_true_spendable_when_the_worker_persist_lags[persist_lag_2]`, `test_rebuild_overstatement_lets_a_prepaid_wallet_overdraft` and `test_redis_loss_mid_call_recovers_exactly_with_no_overdraft_and_no_double_charge`. Decide each on the evidence, against SC-266 and SC-276, as a defect or a test error. If it is a test error, correct the test and say why. If it is a defect, it stays failing.
5. **Attack the fixes.** The new code is the least tested: caller-context policy checks, open-close spans and weekday sets, context-typed numbers, bare unit words, the rebuild schedule, the new triggers and column grants, the erasure verification, the restricted-read path. Over-blocking counts as much as under-blocking. Use the replay in `engineering/spikes/s1-verifier-replay/`.
6. **Mandatory attacks 1 to 5,** each with an explicit result. Attack 4 stays a static audit, and Terraform does not exist yet.
7. **The numbers the founder will read** in `D:\arohaa 2.0 ai\engineering\founder-review-package.md` and `engineering/measurements.md`.

## Not in scope

- The first full stack start (SC-264, FR-27). It is in Wave 1.
- Barge-in and the repeat `saaras:v4` run, dropped by FR-19.
- Items recorded as Wave 1 work in `engineering/STATUS.md`. You may say if one should not wait.

## How findings must be written

As in the earlier parts: severity, requirement with document and line or SC number, class (DEFECT, SPEC GAP, TEST ERROR), and evidence with the exact input, the actual output and the command to reproduce it. State, with counts, what you attacked and could not break.

## Machine limits

The `data` stack is up, and the heavy-step lock at `D:\arohaa 2.0 ai\.claude\heavy.lock` is held for this work, so do not take or remove it. Do not stop, restart or rebuild the stack, and do not start other containers. Run one process at a time. Connections on this machine have stalled before, so commit as soon as each piece is ready.

`uv sync --frozen --all-packages` at the worktree root creates the environment. For stack tests set `AROHHA_STACK_ENV_FILE="D:/arohaa 2.0 ai/infra/docker/.env.local-stack"`.

- Part 1, from the worktree root: `.venv/Scripts/python.exe -m pytest tests/adversarial --ignore=tests/adversarial/part2 -q -p no:cacheprovider`
- Part 2, from the worktree root: `uv run --frozen --package arohha-api-gateway pytest tests/adversarial/part2 -m stack -q -p no:cacheprovider`
- The owners' suites: `pytest -m stack` in `packages/database` and `apps/api-gateway`, and the whole suite in `apps/voice-orchestrator`.

## Deliverables

1. Updated and new attack tests in `tests/adversarial/`, each traceable to a requirement. Tests that show a real defect stay failing and are not marked as expected failures.
2. Sign-off report at `engineering/red-team/P0-final-report.md`, plain language first.
3. A verdict: **PASS** or **BLOCK** for Phase 0, and if BLOCK, exactly what would change it.

## Acceptance tests (paste real output)

1. The whole adversarial suite, with counts.
2. Mandatory attacks 1 to 5, each with an explicit result.
3. The full verifier suite (FR-26) and the 31-test isolation suite, with counts.

Commit your tests and report to your branch in small commits with clear messages and no AI attribution. Do not merge to `main`.
