from __future__ import annotations

from dataclasses import dataclass

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, FieldState
from planning.search import generate_plan


def _activate(action_id: str) -> CandidateAction:
    return CandidateAction(action_id=action_id, action_type=ActionType.ACTIVATE)


@dataclass(frozen=True, slots=True)
class _PlanningBenchmarkScenario:
    name: str
    initial_context: GameContext
    transitions: dict[tuple[int, str], GameContext]
    terminal_scores: dict[int, float]
    immediate_scores: dict[str, float]
    max_depth: int

    def transition(self, context: GameContext, action: CandidateAction) -> GameContext:
        next_context = self.transitions.get((id(context), action.action_id))
        if next_context is None:
            return context.with_legal_actions(())
        return next_context

    def evaluate(self, context: GameContext) -> float:
        return self.terminal_scores.get(id(context), 0.0)


def _build_two_step_combo_scenario(
    *,
    name: str,
    setup_id: str,
    greedy_id: str,
    combo_finish_id: str,
    greedy_finish_id: str,
    combo_terminal_score: float,
    greedy_terminal_score: float,
    immediate_setup_score: float,
    immediate_greedy_score: float,
) -> _PlanningBenchmarkScenario:
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)

    setup = _activate(setup_id)
    greedy = _activate(greedy_id)
    combo_finish = _activate(combo_finish_id)
    greedy_finish = _activate(greedy_finish_id)

    initial = GameContext.from_visible_state(
        self_field=FieldState(hand_count=2),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(setup, greedy, pass_action),
    )
    after_setup = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(combo_finish, pass_action),
    )
    after_greedy = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(greedy_finish, pass_action),
    )

    combo_terminal = GameContext.from_visible_state(
        self_field=FieldState(hand_count=0),
        opponent_field=FieldState(hand_count=0),
        legal_actions=(),
    )
    greedy_terminal = GameContext.from_visible_state(
        self_field=FieldState(hand_count=0),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(),
    )
    pass_terminal = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(),
    )

    transitions = {
        (id(initial), setup.action_id): after_setup,
        (id(initial), greedy.action_id): after_greedy,
        (id(initial), pass_action.action_id): pass_terminal,
        (id(after_setup), combo_finish.action_id): combo_terminal,
        (id(after_setup), pass_action.action_id): pass_terminal,
        (id(after_greedy), greedy_finish.action_id): greedy_terminal,
        (id(after_greedy), pass_action.action_id): pass_terminal,
    }

    terminal_scores = {
        id(combo_terminal): combo_terminal_score,
        id(greedy_terminal): greedy_terminal_score,
        id(pass_terminal): 0.0,
    }

    immediate_scores = {
        setup.action_id: immediate_setup_score,
        greedy.action_id: immediate_greedy_score,
        combo_finish.action_id: 0.0,
        greedy_finish.action_id: 0.0,
        pass_action.action_id: 0.0,
    }

    return _PlanningBenchmarkScenario(
        name=name,
        initial_context=initial,
        transitions=transitions,
        terminal_scores=terminal_scores,
        immediate_scores=immediate_scores,
        max_depth=2,
    )


def _scenario_suite() -> tuple[_PlanningBenchmarkScenario, ...]:
    return (
        _build_two_step_combo_scenario(
            name="setup line unlocks stronger follow-up than immediate summon",
            setup_id="activate-dragon-shrine",
            greedy_id="summon-luster-dragon",
            combo_finish_id="activate-monster-reborn",
            greedy_finish_id="normal-attack",
            combo_terminal_score=9.0,
            greedy_terminal_score=4.0,
            immediate_setup_score=0.5,
            immediate_greedy_score=1.8,
        ),
        _build_two_step_combo_scenario(
            name="bait interaction first then wipe board",
            setup_id="activate-forbidden-droplet",
            greedy_id="activate-raigeki-immediately",
            combo_finish_id="activate-raigeki-after-bait",
            greedy_finish_id="set-backrow",
            combo_terminal_score=8.5,
            greedy_terminal_score=3.0,
            immediate_setup_score=0.4,
            immediate_greedy_score=1.5,
        ),
        _build_two_step_combo_scenario(
            name="resource conversion sequence beats direct push",
            setup_id="activate-trade-in",
            greedy_id="summon-beater",
            combo_finish_id="activate-draw-finisher",
            greedy_finish_id="activate-minor-boost",
            combo_terminal_score=7.0,
            greedy_terminal_score=5.0,
            immediate_setup_score=0.3,
            immediate_greedy_score=1.2,
        ),
        _build_two_step_combo_scenario(
            name="search then extenders outvalue immediate poke",
            setup_id="activate-searcher",
            greedy_id="direct-attack-now",
            combo_finish_id="activate-extender",
            greedy_finish_id="set-pass",
            combo_terminal_score=6.5,
            greedy_terminal_score=2.5,
            immediate_setup_score=0.2,
            immediate_greedy_score=1.0,
        ),
        _build_two_step_combo_scenario(
            name="conservative setup still matches single-step line",
            setup_id="set-protection",
            greedy_id="activate-pressure-card",
            combo_finish_id="activate-safe-finisher",
            greedy_finish_id="activate-safe-finisher-greedy",
            combo_terminal_score=4.0,
            greedy_terminal_score=4.0,
            immediate_setup_score=0.1,
            immediate_greedy_score=0.9,
        ),
    )


def _planned_sequence(scenario: _PlanningBenchmarkScenario) -> tuple[str, ...]:
    plan = generate_plan(
        initial_context=scenario.initial_context,
        transition_fn=scenario.transition,
        evaluate_fn=scenario.evaluate,
        max_depth=scenario.max_depth,
    )
    return tuple(step.action_id for step in plan.steps)


def _single_step_baseline_sequence(scenario: _PlanningBenchmarkScenario) -> tuple[str, ...]:
    context = scenario.initial_context
    selected: list[str] = []

    for _ in range(scenario.max_depth):
        if not context.legal_actions:
            break

        action = max(
            context.legal_actions,
            key=lambda candidate: scenario.immediate_scores.get(
                candidate.action_id, candidate.score
            ),
        )
        selected.append(action.action_id)
        context = scenario.transition(context, action)

    return tuple(selected)


def _evaluate_sequence(scenario: _PlanningBenchmarkScenario, action_ids: tuple[str, ...]) -> float:
    context = scenario.initial_context

    for action_id in action_ids:
        legal_by_id = {action.action_id: action for action in context.legal_actions}
        action = legal_by_id.get(action_id)
        if action is None:
            break
        context = scenario.transition(context, action)

    return scenario.evaluate(context)


def test_planned_sequence_benchmark_matches_or_outperforms_single_step_baseline_sc004() -> None:
    scenarios = _scenario_suite()

    comparisons: list[tuple[float, float]] = []
    strict_improvements = 0
    for scenario in scenarios:
        planned_score = _evaluate_sequence(scenario, _planned_sequence(scenario))
        baseline_score = _evaluate_sequence(scenario, _single_step_baseline_sequence(scenario))
        comparisons.append((planned_score, baseline_score))
        if planned_score > baseline_score:
            strict_improvements += 1

    match_or_outperform_count = sum(1 for planned, baseline in comparisons if planned >= baseline)
    ratio = match_or_outperform_count / len(comparisons)

    # SC-004: planned line should match or outperform single-step baseline
    # in >= 70% of benchmark cases.
    assert ratio >= 0.70
    assert strict_improvements >= 1