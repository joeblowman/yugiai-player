# Quickstart Validation Report (T042)

Date: 2026-07-30
Target: Real engine/protocol implementation path in `yugiai-player` after T040/T041

## Scope

- Execute quickstart scenarios 1-3 using existing automated suites that exercise the implemented engine binding and protocol paths.
- Record outcomes against success criteria SC-001 through SC-005.

## Automated Validation Commands

Command run:

```bash
pytest tests/contract/test_engine_binding.py \
  tests/contract/test_network_protocol.py \
  tests/integration/test_full_duel.py \
  tests/integration/test_single_decision_quality.py \
  tests/integration/test_multi_step_planning.py \
  tests/unit/test_evaluation_benchmark.py \
  tests/unit/test_planning_benchmark.py
```

Observed result summary:

- 24 passed in 1.93s
- No failing tests in the selected Scenario 1/2/3 evidence suites

## Scenario Results

### Scenario 1 - Join and complete a duel (US1)

Evidence:

- `tests/integration/test_full_duel.py`
  - Validates join, decision processing across multiple decision points, clean disconnect, and terminal duel status.
- `tests/contract/test_network_protocol.py`
  - Validates framed CTOS/STOC message handling and response serialization path.
- `tests/contract/test_engine_binding.py`
  - Validates backend query/submit path including `OcgCoreEngineBackend` symbol calls (`OCG_DuelQueryField`, `OCG_DuelSetResponse`, `OCG_DuelProcess`, `OCG_DuelGetMessage`).

Outcome:

- PASS (automated): scenario-level behavior is covered in scripted integration/contract flow.

### Scenario 2 - Contextually sound single decisions (US2)

Evidence:

- `tests/integration/test_single_decision_quality.py`
  - Validates favorable-action selection over worse alternatives in representative decision points.
  - Validates legal-action fallback when no clearly favorable option exists.
- `tests/unit/test_evaluation_benchmark.py`
  - Asserts evaluated policy outperforms legal-default baseline (`evaluated_wins == 3`, `default_wins == 1`).

Outcome:

- PASS (automated): contextual single-step quality checks pass and benchmark assertion passes.

### Scenario 3 - Multi-step planning within a turn (US3)

Evidence:

- `tests/integration/test_multi_step_planning.py`
  - Validates chosen action sequence matches/outperforms single-step-only baseline.
  - Validates planner use when budget permits and fallback when budget is exhausted.
- `tests/unit/test_planning_benchmark.py`
  - Asserts planned-line match/outperform ratio is at least 70% (`ratio >= 0.70`).

Outcome:

- PASS (automated): multi-step planning behavior and SC threshold assertion pass.

## Success Criteria Mapping (SC-001..SC-005)

| Success criterion | Automated evidence | Result | Notes |
|---|---|---|---|
| SC-001: >=95% duel completion without crash/manual intervention | `tests/integration/test_full_duel.py`, lifecycle assertions in duel/session tests | Partial (directionally PASS) | Covered on scripted integration path; not yet measured as a large-sample live-room rate metric. |
| SC-002: legal action within turn-time expectations in >=99% decision points | Decision-loop and planning-budget/fallback tests in integration/unit suites | Partial (directionally PASS) | Deadline/fallback behavior validated in automated tests; no live-room percentile timing dataset captured in this run. |
| SC-003: >=80% best single-action selection on benchmark states | `tests/unit/test_evaluation_benchmark.py` (`3/3` in current suite) | PASS | Current benchmark fixture set satisfies threshold. |
| SC-004: >=70% best-combination match/outperform rate | `tests/unit/test_planning_benchmark.py` (`ratio >= 0.70`) | PASS | Threshold enforced by test assertion and passed. |
| SC-005: zero illegal actions rejected by core engine | Engine binding + protocol submission contract coverage, scripted duel submission flow | Partial (directionally PASS) | No illegal-action rejection observed in covered suites; full zero-rejection claim still requires live-room/high-volume runs against real duel traffic. |

## Residual Manual/Live-Room Gaps

- No direct live EDOPro room run was executed in this validation pass; evidence is from automated scripted/contracted flows.
- SC-001 and SC-002 require higher-volume operational runs to establish rates (duel completion %, decision-time % across many decision points).
- SC-005 requires a broader live or replay-driven run log to claim strict zero illegal engine rejections across a benchmark population.

## Conclusion

- T042 automation-backed validation for quickstart scenarios 1-3 is complete and passing for the current implementation.
- SC-003 and SC-004 are directly validated and passing via benchmark assertions.
- SC-001, SC-002, and SC-005 are validated functionally in automation but still need live-room/high-volume evidence collection for strict quantitative sign-off.