# Algorithm and engine-binding research

## Summary

The implementation uses a thin Python-facing boundary around the `ygopro-core-yugiai` engine and a bounded search loop for multi-step planning. The design retains the engine as the source of truth for legality and resolution while keeping the decision logic in Python for easier experimentation and testing.

## Engine binding approach

The binding layer is structured as a small adapter so that the bot can query legal actions, submit actions, and fork contexts without duplicating rule logic in Python. This keeps the engine integration isolated and allows future binding swaps without changing the evaluation and planning code.

## Search approach

The planner uses iterative deepening with a bounded depth and a simple pruning strategy, trading off accuracy against turn-time budget. It is intentionally conservative so that the bot can fall back to the single-step evaluator when planning would exceed the available time budget.

## Benchmark notes

Benchmark evidence below is captured directly from `tests/unit/test_evaluation_benchmark.py`
and `tests/unit/test_planning_benchmark.py`.

### Reproducible command

```bash
PYTHONPATH=src pytest tests/unit/test_evaluation_benchmark.py tests/unit/test_planning_benchmark.py -vv --durations=0 --durations-min=0
```

### Environment used for captured measurements

- OS/kernel: Linux 6.18.33.2-microsoft-standard-WSL2 (x86_64)
- CPU: 13th Gen Intel(R) Core(TM) i5-13500, 20 logical CPUs
- Python: 3.14.4
- pytest: 9.1.1
- Project root: `yugiai-player/`

### Evaluation benchmark measurements (`test_evaluation_benchmark.py`)

- Scenario quality suite size: 3 scenarios
	- Evaluated policy wins: 3/3
	- Legal-default baseline wins: 1/3
- Batch scoring equivalence fixture:
	- Batch size: 700 legal actions
	- Assertion: Python batch scorer and numba batch scorer return identical action->score maps
- Hot-loop timing fixture (`test_numba_hot_loop_benchmark_evidence_for_large_batches`):
	- Batch size: 700 legal actions
	- Timing method: median of 5 samples, each sample runs 300 rounds
	- Measured median runtime (this environment):
		- Python batch path: 0.190800 s
		- numba batch path call (fallback path in this run): 0.190375 s
	- Backend availability during this capture: `_HAS_NUMBA_BACKEND=False`
	- Pytest slowest test duration reported for this test: 1.83-1.84 s

### Planning benchmark measurements (`test_planning_benchmark.py`)

- Scenario suite size: 5 scenarios
- Search depth in fixtures: max depth = 2
- Acceptance metric in test (`SC-004`): planned line should match or outperform
	single-step baseline in >= 70% of scenarios
- Measured outcome in this environment:
	- Match-or-outperform count: 5/5
	- Ratio: 1.000 (100%)
	- Strict improvements: 4/5
	- Scenario scores (planned vs single-step baseline):
		- setup line unlocks stronger follow-up than immediate summon: 9.0 vs 4.0
		- bait interaction first then wipe board: 8.5 vs 3.0
		- resource conversion sequence beats direct push: 7.0 vs 5.0
		- search then extenders outvalue immediate poke: 6.5 vs 2.5
		- conservative setup still matches single-step line: 4.0 vs 4.0

### Scope and claim boundaries

- These measurements are unit-level synthetic benchmark fixtures, not full duel wall-clock
	performance measurements.
- Timings and ratios are environment-dependent and should be interpreted as local evidence
	that supports algorithm choices, not universal guarantees.
- The data here documents observed behavior under the exact command and environment above,
	in line with Constitution Principle IV benchmark-recording expectations.
