from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from evaluation.scorer import score_actions
from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.scoring_profile import ScoringProfile


def rank_actions(
    context: GameContext,
    *,
    profile: ScoringProfile | None = None,
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None,
) -> tuple[CandidateAction, ...]:
    scored_actions = score_actions(
        context,
        profile=profile,
        model_score_fn=model_score_fn,
    )
    ranked_actions = sorted(
        scored_actions,
        key=lambda action: (-float(action.score), action.action_id),
    )
    return tuple(
        replace(action, rank=index)
        for index, action in enumerate(ranked_actions, start=1)
    )


def select_best_action(
    context: GameContext,
    *,
    profile: ScoringProfile | None = None,
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None,
) -> CandidateAction | None:
    ranked_actions = rank_actions(context, profile=profile, model_score_fn=model_score_fn)
    if not ranked_actions:
        return None
    return ranked_actions[0]