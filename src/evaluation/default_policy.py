from __future__ import annotations

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType


def select_default_action(context: GameContext) -> CandidateAction:
    if not context.legal_actions:
        raise ValueError("no legal actions available for default selection")

    for action in context.legal_actions:
        if action.action_type is ActionType.PASS:
            return action

    return context.legal_actions[0]