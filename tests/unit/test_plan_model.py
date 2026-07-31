from __future__ import annotations

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, FieldState
from planning.plan import Plan, revalidate_or_invalidate_plan
from planning.search import generate_plan


def _pass_action() -> CandidateAction:
    return CandidateAction(action_id="pass", action_type=ActionType.PASS)


def _activate_action(action_id: str) -> CandidateAction:
    return CandidateAction(action_id=action_id, action_type=ActionType.ACTIVATE)


def test_generate_plan_constructs_plan_model_with_data_model_fields() -> None:
    setup = _activate_action("setup")
    finish = _activate_action("finish")
    fallback = _pass_action()

    initial = GameContext.from_visible_state(
        self_field=FieldState(hand_count=2),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(setup, fallback),
    )
    middle = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(finish, fallback),
    )
    terminal = GameContext.from_visible_state(
        self_field=FieldState(hand_count=0),
        opponent_field=FieldState(hand_count=0),
    )

    transitions = {
        (id(initial), "setup"): middle,
        (id(initial), "pass"): initial.with_legal_actions(()),
        (id(middle), "finish"): terminal,
        (id(middle), "pass"): middle.with_legal_actions(()),
    }

    def transition(context: GameContext, action: CandidateAction) -> GameContext:
        return transitions.get((id(context), action.action_id), context.with_legal_actions(()))

    def evaluate(context: GameContext) -> float:
        if context is terminal:
            return 7.0
        return 0.0

    plan = generate_plan(
        initial_context=initial,
        transition_fn=transition,
        evaluate_fn=evaluate,
        max_depth=2,
    )

    assert isinstance(plan, Plan)
    assert isinstance(plan.plan_id, str) and plan.plan_id
    assert tuple(step.action_id for step in plan.steps)[:2] == ("setup", "finish")
    assert plan.projected_score == 7.0
    assert plan.horizon == 2


def test_plan_reevaluates_when_context_version_or_signature_changes() -> None:
    first = _activate_action("first")
    second = _activate_action("second")
    fallback = _pass_action()

    original = GameContext.from_visible_state(
        self_field=FieldState(hand_count=2),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(first, fallback),
    )
    middle = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(second, fallback),
    )
    terminal = GameContext.from_visible_state(
        self_field=FieldState(hand_count=0),
        opponent_field=FieldState(hand_count=0),
    )

    def transition(context: GameContext, action: CandidateAction) -> GameContext:
        if action.action_id == "first":
            return middle
        if context is middle and action.action_id == "second":
            return terminal
        return context.with_legal_actions(())

    def evaluate(context: GameContext) -> float:
        if context is terminal:
            return 10.0
        return -1.0

    plan = Plan.from_search_output(
        steps=(first, second),
        projected_score=1.0,
        context=original,
        depth_reached=2,
        context_version=1,
    )

    intervening_context = GameContext.from_visible_state(
        self_field=FieldState(hand_count=3),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(first, fallback),
    )

    # Re-evaluation is required because the context version changed.
    updated = revalidate_or_invalidate_plan(
        plan,
        context=intervening_context,
        transition_fn=transition,
        evaluate_fn=evaluate,
        context_version=2,
    )

    assert updated.invalidated is False
    assert updated.projected_score == 10.0
    assert updated.context_version == 2
    assert updated.horizon == 2


def test_plan_invalidates_when_intervening_state_makes_step_illegal() -> None:
    keep = _activate_action("keep-line")
    follow_up = _activate_action("follow-up")
    fallback = _pass_action()

    baseline = GameContext.from_visible_state(
        self_field=FieldState(hand_count=2),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(keep, fallback),
    )
    branch = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(follow_up, fallback),
    )

    def transition(context: GameContext, action: CandidateAction) -> GameContext:
        if context is baseline and action.action_id == keep.action_id:
            return branch
        return context.with_legal_actions(())

    def evaluate(context: GameContext) -> float:
        return 3.0 if context is branch else 0.0

    plan = Plan.from_search_output(
        steps=(keep, follow_up),
        projected_score=5.0,
        context=baseline,
        depth_reached=2,
        context_version=1,
    )

    # Intervening change removes the first action from legal options.
    intervening_context = GameContext.from_visible_state(
        self_field=FieldState(hand_count=2),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(fallback,),
    )

    invalidated = revalidate_or_invalidate_plan(
        plan,
        context=intervening_context,
        transition_fn=transition,
        evaluate_fn=evaluate,
        context_version=2,
    )

    assert invalidated.invalidated is True
    assert invalidated.invalidation_reason is not None