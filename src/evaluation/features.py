from __future__ import annotations

from dataclasses import dataclass

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, CardRef, DecisionKind, FieldState


@dataclass(slots=True)
class BoardStateFeatures:
    """Visible board-state signals used by the heuristic planner."""

    visible_monsters: int = 0
    visible_spell_traps: int = 0
    self_monsters: int = 0
    opponent_monsters: int = 0
    self_spell_traps: int = 0
    opponent_spell_traps: int = 0
    self_hand_count: int = 0
    opponent_hand_count: int = 0
    self_graveyard_count: int = 0
    opponent_graveyard_count: int = 0
    face_down_count: int = 0
    has_visible_opponent_board: bool = False


@dataclass(slots=True)
class ActionFeatures:
    """Visible action metadata used to score an action."""

    action_type: ActionType | None = None
    source_card_name: str | None = None
    source_card_id: int | None = None
    is_pass: bool = False
    is_activation: bool = False
    is_known_removal: bool = False


@dataclass(slots=True)
class DecisionContextFeatures:
    """Shared feature bundle for scoring a candidate action in a decision context."""

    board_state: BoardStateFeatures
    action: ActionFeatures
    decision_kind: DecisionKind | None = None
    phase: str | None = None
    chain_depth: int = 0
    has_visible_opponent_board: bool = False


_KNOWN_REMOVAL_CARD_NAMES = frozenset(
    {
        "Dark Hole",
        "Lightning Storm",
        "Mirror Force",
        "Raigeki",
        "Torrential Tribute",
    }
)


def _card_name(card: CardRef | None) -> str | None:
    return card.name if card is not None else None


def _card_id(card: CardRef | None) -> int | None:
    return card.card_id if card is not None else None


def extract_board_state_features(
    self_field: FieldState | None = None,
    *,
    opponent_field: FieldState | None = None,
) -> BoardStateFeatures:
    self_field = self_field or FieldState()
    opponent_field = opponent_field or FieldState()
    return BoardStateFeatures(
        visible_monsters=len(opponent_field.monster_zones),
        visible_spell_traps=len(opponent_field.spell_trap_zones),
        self_monsters=len(self_field.monster_zones),
        opponent_monsters=len(opponent_field.monster_zones),
        self_spell_traps=len(self_field.spell_trap_zones),
        opponent_spell_traps=len(opponent_field.spell_trap_zones),
        self_hand_count=self_field.hand_count or len(self_field.hand),
        opponent_hand_count=opponent_field.hand_count or len(opponent_field.hand),
        self_graveyard_count=len(self_field.graveyard),
        opponent_graveyard_count=len(opponent_field.graveyard),
        face_down_count=opponent_field.face_down_count,
        has_visible_opponent_board=bool(opponent_field.monster_zones or opponent_field.spell_trap_zones),
    )


def extract_action_features(action: CandidateAction | None) -> ActionFeatures:
    if action is None:
        return ActionFeatures()

    source_card = action.source_card
    source_card_name = _card_name(source_card)
    is_activation = action.action_type is ActionType.ACTIVATE
    is_pass = action.action_type is ActionType.PASS
    is_known_removal = bool(source_card_name in _KNOWN_REMOVAL_CARD_NAMES)

    return ActionFeatures(
        action_type=action.action_type,
        source_card_name=source_card_name,
        source_card_id=_card_id(source_card),
        is_pass=is_pass,
        is_activation=is_activation,
        is_known_removal=is_known_removal,
    )


def extract_decision_context_features(
    context: GameContext,
    action: CandidateAction | None = None,
) -> DecisionContextFeatures:
    board_state = extract_board_state_features(
        context.self_field,
        opponent_field=context.opponent_field,
    )
    decision_kind = None
    phase = None
    if context.decision_point is not None:
        decision_kind = context.decision_point.kind
        phase = context.decision_point.kind.value

    return DecisionContextFeatures(
        board_state=board_state,
        action=extract_action_features(action),
        decision_kind=decision_kind,
        phase=phase,
        chain_depth=len(context.chain_stack),
        has_visible_opponent_board=board_state.has_visible_opponent_board,
    )


def extract_visible_state_features(
    context: GameContext,
    action: CandidateAction | None = None,
) -> DecisionContextFeatures:
    return extract_decision_context_features(context, action=action)


__all__ = [
    "ActionFeatures",
    "BoardStateFeatures",
    "DecisionContextFeatures",
    "extract_action_features",
    "extract_board_state_features",
    "extract_decision_context_features",
    "extract_visible_state_features",
]
