from __future__ import annotations

import importlib

import pytest

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, CardRef, FieldState, Seat


def _card(
    card_id: int,
    *,
    controller: Seat,
    location: str,
    sequence: int | None = None,
    name: str | None = None,
    face_down: bool = False,
) -> CardRef:
    return CardRef(
        card_id=card_id,
        controller=controller,
        location=location,
        sequence=sequence,
        name=name,
        face_down=face_down,
    )


def _score_by_action_id(context: GameContext) -> dict[str, float]:
    try:
        scorer = importlib.import_module("evaluation.scorer")
    except ModuleNotFoundError as exc:
        raise AssertionError("evaluation.scorer.score_actions is not implemented yet") from exc

    score_actions = getattr(scorer, "score_actions", None)
    if score_actions is None:
        pytest.fail("evaluation.scorer.score_actions is not implemented yet")

    scored_actions = score_actions(context)
    if isinstance(scored_actions, GameContext):
        actions = scored_actions.legal_actions
    elif scored_actions is None:
        actions = context.legal_actions
    else:
        actions = tuple(scored_actions)

    return {action.action_id: action.score for action in actions}


def _ranked_actions(context: GameContext) -> tuple[CandidateAction, ...]:
    try:
        ranker = importlib.import_module("evaluation.ranker")
    except ModuleNotFoundError as exc:
        raise AssertionError("evaluation.ranker.rank_actions is not implemented yet") from exc

    rank_actions = getattr(ranker, "rank_actions", None)
    if rank_actions is None:
        pytest.fail("evaluation.ranker.rank_actions is not implemented yet")

    ranked_actions = rank_actions(context)
    return tuple(ranked_actions)


def _selected_action(context: GameContext) -> CandidateAction | None:
    try:
        ranker = importlib.import_module("evaluation.ranker")
    except ModuleNotFoundError as exc:
        raise AssertionError("evaluation.ranker.select_best_action is not implemented yet") from exc

    select_best_action = getattr(ranker, "select_best_action", None)
    if select_best_action is None:
        pytest.fail("evaluation.ranker.select_best_action is not implemented yet")

    return select_best_action(context)


def test_score_actions_prefers_visible_threat_removal_over_pass() -> None:
    activate_removal = CandidateAction(
        action_id="activate-raigeki",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            12580477,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Raigeki",
        ),
    )
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    context = GameContext.from_visible_state(
        self_field=FieldState(hand=(activate_removal.source_card,), hand_count=1),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    89631139,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Blue-Eyes White Dragon",
                ),
            ),
        ),
        legal_actions=(pass_action, activate_removal),
    )

    score_by_action_id = _score_by_action_id(context)

    assert (
        score_by_action_id[activate_removal.action_id] > score_by_action_id[pass_action.action_id]
    )


def test_score_actions_does_not_reward_unknown_action_without_visible_upside() -> None:
    unknown_activation = CandidateAction(
        action_id="activate-unknown",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            99999999,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Unmapped Combo Card",
        ),
    )
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    context = GameContext.from_visible_state(
        self_field=FieldState(hand=(unknown_activation.source_card,), hand_count=1),
        opponent_field=FieldState(
            hand_count=2,
            face_down_count=2,
        ),
        legal_actions=(pass_action, unknown_activation),
    )

    score_by_action_id = _score_by_action_id(context)

    assert (
        score_by_action_id[unknown_activation.action_id]
        <= score_by_action_id[pass_action.action_id]
    )


def test_rank_actions_orders_candidates_by_score_and_assigns_ranks() -> None:
    activate_removal = CandidateAction(
        action_id="activate-raigeki",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            12580477,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Raigeki",
        ),
    )
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    context = GameContext.from_visible_state(
        self_field=FieldState(hand=(activate_removal.source_card,), hand_count=1),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    89631139,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Blue-Eyes White Dragon",
                ),
            ),
        ),
        legal_actions=(pass_action, activate_removal),
    )

    ranked_actions = _ranked_actions(context)

    assert [action.action_id for action in ranked_actions] == ["activate-raigeki", "pass"]
    assert [action.rank for action in ranked_actions] == [1, 2]


def test_rank_actions_prefers_a_summon_over_pass_when_board_position_is_favorable() -> None:
    summon_action = CandidateAction(
        action_id="summon-guardian",
        action_type=ActionType.SUMMON,
        source_card=_card(
            10000010,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Guardian",
        ),
    )
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    context = GameContext.from_visible_state(
        self_field=FieldState(hand=(summon_action.source_card,), hand_count=1),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    89631139,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Blue-Eyes White Dragon",
                ),
            ),
        ),
        legal_actions=(pass_action, summon_action),
    )

    ranked_actions = _ranked_actions(context)

    assert [action.action_id for action in ranked_actions] == ["summon-guardian", "pass"]
    assert ranked_actions[0].score > ranked_actions[1].score


def test_select_best_action_returns_none_when_no_scored_candidates_are_available() -> None:
    context = GameContext.from_visible_state(
        self_field=FieldState(),
        opponent_field=FieldState(),
    )

    selected_action = _selected_action(context)

    assert selected_action is None