from __future__ import annotations

from dataclasses import replace

from evaluation.scorer import score_actions
from models.candidate_action import CandidateAction
from models.game_context import GameContext


def rank_actions(context: GameContext) -> tuple[CandidateAction, ...]:
    scored_actions = score_actions(context)
    ranked_actions = sorted(
        scored_actions,
        key=lambda action: action.score,
        reverse=True,
    )
    return tuple(
        replace(action, rank=index)
        for index, action in enumerate(ranked_actions, start=1)
    )


def select_best_action(context: GameContext) -> CandidateAction | None:
    ranked_actions = rank_actions(context)
    if not ranked_actions:
        return None
    return ranked_actions[0]