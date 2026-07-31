from __future__ import annotations

from collections.abc import Sequence
from dataclasses import replace

try:
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover - exercised in environments without numpy
    np = None

try:
    from numba import njit
except ModuleNotFoundError:  # pragma: no cover - exercised in environments without numba
    njit = None

from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType

_PASS_SCORE = 0.0
_KNOWN_ACTIVATION_SCORE = -0.1
_VISIBLE_THREAT_REMOVAL_BONUS = 2.0
_VISIBLE_OPPONENT_MONSTER_BONUS = 0.25
_NUMBA_MIN_BATCH_SIZE = 64

_ACTION_CODE_OTHER = 0
_ACTION_CODE_PASS = 1
_ACTION_CODE_ACTIVATE = 2

_HAS_NUMBA_BACKEND = np is not None and njit is not None

_KNOWN_REMOVAL_CARD_NAMES = frozenset(
    {
        "Dark Hole",
        "Lightning Storm",
        "Mirror Force",
        "Raigeki",
        "Torrential Tribute",
    }
)


def _score_kernel_python(
    action_codes: Sequence[int],
    has_named_source: Sequence[int],
    known_removal: Sequence[int],
    visible_monsters: int,
) -> tuple[float, ...]:
    scores: list[float] = []
    for index, action_code in enumerate(action_codes):
        action_code = int(action_code)
        score = _PASS_SCORE if action_code == _ACTION_CODE_PASS else -0.05

        if action_code == _ACTION_CODE_ACTIVATE and int(has_named_source[index]) == 1:
            score += _KNOWN_ACTIVATION_SCORE
            if int(known_removal[index]) == 1 and visible_monsters > 0:
                score += _VISIBLE_THREAT_REMOVAL_BONUS
                score += visible_monsters * _VISIBLE_OPPONENT_MONSTER_BONUS

        scores.append(score)
    return tuple(scores)


if _HAS_NUMBA_BACKEND:

    @njit(cache=True)
    def _score_kernel_numba(  # pragma: no cover - validated through wrapper tests
        action_codes: np.ndarray,
        has_named_source: np.ndarray,
        known_removal: np.ndarray,
        visible_monsters: int,
    ) -> np.ndarray:
        scores = np.empty(action_codes.shape[0], dtype=np.float64)
        for index in range(action_codes.shape[0]):
            action_code = int(action_codes[index])
            score = _PASS_SCORE if action_code == _ACTION_CODE_PASS else -0.05

            if action_code == _ACTION_CODE_ACTIVATE and int(has_named_source[index]) == 1:
                score += _KNOWN_ACTIVATION_SCORE
                if int(known_removal[index]) == 1 and visible_monsters > 0:
                    score += _VISIBLE_THREAT_REMOVAL_BONUS
                    score += visible_monsters * _VISIBLE_OPPONENT_MONSTER_BONUS

            scores[index] = score

        return scores


def _action_code(action: CandidateAction) -> int:
    if action.action_type is ActionType.PASS:
        return _ACTION_CODE_PASS
    if action.action_type is ActionType.ACTIVATE:
        return _ACTION_CODE_ACTIVATE
    return _ACTION_CODE_OTHER


def _build_kernel_inputs(context: GameContext) -> tuple[list[int], list[int], list[int], int]:
    actions = context.legal_actions
    action_codes = [0] * len(actions)
    has_named_source = [0] * len(actions)
    known_removal = [0] * len(actions)

    for index, action in enumerate(actions):
        action_codes[index] = _action_code(action)

        source_card_name = action.source_card.name if action.source_card else None
        if source_card_name:
            has_named_source[index] = 1
            if source_card_name in _KNOWN_REMOVAL_CARD_NAMES:
                known_removal[index] = 1

    visible_monsters = len(context.opponent_field.monster_zones)
    return action_codes, has_named_source, known_removal, visible_monsters


def _score_actions_python_batch(context: GameContext) -> tuple[CandidateAction, ...]:
    action_codes, has_named_source, known_removal, visible_monsters = _build_kernel_inputs(context)
    scores = _score_kernel_python(
        action_codes=action_codes,
        has_named_source=has_named_source,
        known_removal=known_removal,
        visible_monsters=visible_monsters,
    )
    return tuple(
        replace(action, score=float(scores[index]))
        for index, action in enumerate(context.legal_actions)
    )


def _can_use_numba(context: GameContext) -> bool:
    return _HAS_NUMBA_BACKEND and len(context.legal_actions) >= _NUMBA_MIN_BATCH_SIZE


def _score_actions_numba_batch(context: GameContext) -> tuple[CandidateAction, ...]:
    if not _HAS_NUMBA_BACKEND:
        return _score_actions_python_batch(context)

    action_codes, has_named_source, known_removal, visible_monsters = _build_kernel_inputs(context)
    try:
        scores = _score_kernel_numba(
            action_codes=np.array(action_codes, dtype=np.int8),
            has_named_source=np.array(has_named_source, dtype=np.int8),
            known_removal=np.array(known_removal, dtype=np.int8),
            visible_monsters=visible_monsters,
        )
    except Exception:
        # Keep scoring resilient even if numba runtime/JIT issues occur.
        return _score_actions_python_batch(context)

    return tuple(
        replace(action, score=float(scores[index]))
        for index, action in enumerate(context.legal_actions)
    )


def score_actions(context: GameContext) -> tuple[CandidateAction, ...]:
    if _can_use_numba(context):
        return _score_actions_numba_batch(context)
    return _score_actions_python_batch(context)


def _score_action(context: GameContext, action: CandidateAction) -> CandidateAction:
    score = _base_score(action)

    if action.action_type is ActionType.ACTIVATE:
        score += _activation_score(context, action)

    return replace(action, score=score)


def _base_score(action: CandidateAction) -> float:
    if action.action_type is ActionType.PASS:
        return _PASS_SCORE
    return -0.05


def _activation_score(context: GameContext, action: CandidateAction) -> float:
    source_card = action.source_card
    if source_card is None or not source_card.name:
        return 0.0

    score = _KNOWN_ACTIVATION_SCORE
    if source_card.name in _KNOWN_REMOVAL_CARD_NAMES:
        visible_monsters = len(context.opponent_field.monster_zones)
        if visible_monsters:
            score += _VISIBLE_THREAT_REMOVAL_BONUS
            score += visible_monsters * _VISIBLE_OPPONENT_MONSTER_BONUS
    return score