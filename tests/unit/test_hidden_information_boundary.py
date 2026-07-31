from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.game_context import GameContext
from models.types import ActionType, CardRef, ChainLink, DecisionKind, FieldState, Seat


def test_game_context_redacts_opponent_hidden_information() -> None:
    self_field = FieldState(
        hand=(CardRef(card_id=1001, controller=Seat.PLAYER_1, name="Visible Hand Card"),),
        monster_zones=(CardRef(card_id=2001, controller=Seat.PLAYER_1, name="Own Monster"),),
    )
    opponent_field = FieldState(
        hand=(
            CardRef(card_id=3001, controller=Seat.PLAYER_2, name="Hidden Opponent Card"),
            CardRef(card_id=3002, controller=Seat.PLAYER_2, name="Another Hidden Card"),
        ),
        hand_count=2,
        face_down_count=3,
    )
    decision_point = DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION)
    legal_actions = (
        CandidateAction(action_id="a1", action_type=ActionType.PASS),
    )

    context = GameContext.from_visible_state(
        self_field=self_field,
        opponent_field=opponent_field,
        chain_stack=(ChainLink(effect_description="chain"),),
        legal_actions=legal_actions,
        decision_point=decision_point,
    )

    assert context.self_field.hand == self_field.hand
    assert context.opponent_field.hand == ()
    assert context.opponent_field.hand_count == 2
    assert context.opponent_field.face_down_count == 3
    assert context.decision_point is decision_point
    assert decision_point.context_ref is context
    assert context.legal_actions == legal_actions

