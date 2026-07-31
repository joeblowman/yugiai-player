from __future__ import annotations

import pytest

from evaluation.default_policy import select_default_action
from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, FieldState


def _make_context(*legal_actions: CandidateAction) -> GameContext:
    return GameContext(
        self_field=FieldState(),
        opponent_field=FieldState(),
        legal_actions=legal_actions,
    )


def test_select_default_action_prefers_pass_when_available() -> None:
    preferred = CandidateAction(action_id="pass-1", action_type=ActionType.PASS)
    fallback = CandidateAction(action_id="summon-1", action_type=ActionType.SUMMON)
    context = _make_context(fallback, preferred)

    assert select_default_action(context) is preferred


def test_select_default_action_returns_first_legal_action_when_pass_unavailable() -> None:
    first = CandidateAction(action_id="summon-1", action_type=ActionType.SUMMON)
    second = CandidateAction(action_id="set-1", action_type=ActionType.SET)
    context = _make_context(first, second)

    assert select_default_action(context) is first


def test_select_default_action_rejects_empty_legal_action_set() -> None:
    context = _make_context()

    with pytest.raises(ValueError, match="no legal actions available"):
        select_default_action(context)