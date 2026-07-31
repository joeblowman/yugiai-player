from __future__ import annotations

import pytest

from evaluation.default_policy import select_default_action
from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, FieldState
from planning.plan import Plan
from planning.search import generate_plan


def _make_context(*legal_actions: CandidateAction) -> GameContext:
    return GameContext(
        self_field=FieldState(), opponent_field=FieldState(), legal_actions=legal_actions
    )


def test_default_policy_raises_when_no_legal_actions_exist() -> None:
    context = _make_context()

    with pytest.raises(ValueError, match="no legal actions available"):
        select_default_action(context)


def test_generate_plan_returns_evaluation_when_no_actions_are_available() -> None:
    context = _make_context()

    plan = generate_plan(
        initial_context=context,
        transition_fn=lambda ctx, action: ctx,
        evaluate_fn=lambda ctx: 7.0,
        max_depth=2,
    )

    assert plan.steps == ()
    assert plan.projected_score == 7.0


def test_plan_revalidation_marks_steps_invalid_after_state_changes() -> None:
    action = CandidateAction(action_id="activate", action_type=ActionType.ACTIVATE)
    initial_context = _make_context(action)
    plan = Plan.from_search_output(
        steps=(action,),
        projected_score=3.5,
        context=initial_context,
        depth_reached=1,
    )

    invalidated = plan.reevaluate(
        context=initial_context.with_legal_actions(tuple()),
        transition_fn=lambda ctx, step: ctx,
        evaluate_fn=lambda ctx: 0.0,
    )

    assert invalidated.invalidated is True
    assert "no longer legal" in invalidated.invalidation_reason
