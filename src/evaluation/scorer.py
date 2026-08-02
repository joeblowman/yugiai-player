from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import replace

try:
    import numpy as np
except ModuleNotFoundError:  # pragma: no cover - exercised in environments without numpy
    np = None

try:
    from numba import njit
except ModuleNotFoundError:  # pragma: no cover - exercised in environments without numba
    njit = None

from evaluation.features import DecisionContextFeatures, extract_visible_state_features
from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.scoring_profile import ScoringProfile
from models.types import ActionType

_PASS_SCORE = 0.0
_KNOWN_ACTIVATION_SCORE = -0.1
_VISIBLE_THREAT_REMOVAL_BONUS = 2.0
_VISIBLE_OPPONENT_MONSTER_BONUS = 0.25
_NUMBA_MIN_BATCH_SIZE = 64

_ACTION_CODE_OTHER = 0
_ACTION_CODE_PASS = 1
_ACTION_CODE_ACTIVATE = 2
_ACTION_CODE_SUMMON = 3
_ACTION_CODE_ATTACK = 4
_ACTION_CODE_SET = 5

_HAS_NUMBA_BACKEND = np is not None and njit is not None


def _score_kernel_python(
    action_codes: Sequence[int],
    has_named_source: Sequence[int],
    known_removal: Sequence[int],
    visible_monsters: int,
    has_visible_opponent_board: int,
    profile: ScoringProfile,
) -> tuple[float, ...]:
    scores: list[float] = []
    for index, action_code in enumerate(action_codes):
        action_code = int(action_code)
        score = profile.pass_score if action_code == _ACTION_CODE_PASS else profile.base_action_penalty

        if action_code == _ACTION_CODE_ACTIVATE and int(has_named_source[index]) == 1:
            score += profile.activation_score
            if int(known_removal[index]) == 1 and visible_monsters > 0:
                score += profile.visible_threat_removal_bonus
                score += visible_monsters * profile.visible_monster_bonus
        elif action_code == _ACTION_CODE_SUMMON and has_visible_opponent_board == 1:
            score += profile.visible_monster_bonus
        elif action_code == _ACTION_CODE_ATTACK and visible_monsters > 0:
            score += profile.visible_monster_bonus
        elif action_code == _ACTION_CODE_SET and has_visible_opponent_board == 1:
            score += profile.visible_monster_bonus * 0.5

        scores.append(score)
    return tuple(scores)


if _HAS_NUMBA_BACKEND:

    @njit(cache=True, fastmath=True)
    def _score_kernel_numba(  # pragma: no cover - validated through wrapper tests
        action_codes: np.ndarray,
        has_named_source: np.ndarray,
        known_removal: np.ndarray,
        visible_monsters: int,
        has_visible_opponent_board: int,
        pass_score: float,
        base_action_penalty: float,
        activation_score: float,
        visible_threat_removal_bonus: float,
        visible_monster_bonus: float,
    ) -> np.ndarray:
        scores = np.empty(action_codes.shape[0], dtype=np.float64)
        for index in range(action_codes.shape[0]):
            action_code = int(action_codes[index])
            score = pass_score if action_code == _ACTION_CODE_PASS else base_action_penalty

            if action_code == _ACTION_CODE_ACTIVATE and int(has_named_source[index]) == 1:
                score += activation_score
                if int(known_removal[index]) == 1 and visible_monsters > 0:
                    score += visible_threat_removal_bonus
                    score += visible_monsters * visible_monster_bonus
            elif action_code == _ACTION_CODE_SUMMON and has_visible_opponent_board == 1:
                score += visible_monster_bonus
            elif action_code == _ACTION_CODE_ATTACK and visible_monsters > 0:
                score += visible_monster_bonus
            elif action_code == _ACTION_CODE_SET and has_visible_opponent_board == 1:
                score += visible_monster_bonus * 0.5

            scores[index] = score

        return scores


def _action_code(action: CandidateAction) -> int:
    if action.action_type is ActionType.PASS:
        return _ACTION_CODE_PASS
    if action.action_type is ActionType.ACTIVATE:
        return _ACTION_CODE_ACTIVATE
    if action.action_type is ActionType.SUMMON:
        return _ACTION_CODE_SUMMON
    if action.action_type is ActionType.ATTACK:
        return _ACTION_CODE_ATTACK
    if action.action_type is ActionType.SET:
        return _ACTION_CODE_SET
    return _ACTION_CODE_OTHER


def _build_kernel_inputs(context: GameContext) -> tuple[list[int], list[int], list[int], int, int]:
    actions = context.legal_actions
    action_codes = [0] * len(actions)
    has_named_source = [0] * len(actions)
    known_removal = [0] * len(actions)

    for index, action in enumerate(actions):
        action_codes[index] = _action_code(action)

        source_card_name = action.source_card.name if action.source_card else None
        if source_card_name:
            has_named_source[index] = 1
            if source_card_name in {
                "Dark Hole",
                "Lightning Storm",
                "Mirror Force",
                "Raigeki",
                "Torrential Tribute",
            }:
                known_removal[index] = 1

    if context.decision_point is not None and context.decision_point.scoring_profile is not None:
        feature_bundle = extract_visible_state_features(context)
        visible_monsters = feature_bundle.board_state.visible_monsters
        has_visible_opponent_board = int(feature_bundle.board_state.has_visible_opponent_board)
    else:
        visible_monsters = len(context.opponent_field.monster_zones)
        has_visible_opponent_board = int(
            bool(context.opponent_field.monster_zones or context.opponent_field.spell_trap_zones)
        )
    return action_codes, has_named_source, known_removal, visible_monsters, has_visible_opponent_board


def _score_actions_python_batch(
    context: GameContext,
    *,
    profile: ScoringProfile | None = None,
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None,
) -> tuple[CandidateAction, ...]:
    profile = profile or _profile_for_context(context)
    return tuple(
        _score_action(
            context,
            action,
            profile=profile,
            model_score_fn=model_score_fn,
        )
        for action in context.legal_actions
    )


def _can_use_numba(context: GameContext) -> bool:
    return _HAS_NUMBA_BACKEND and len(context.legal_actions) >= _NUMBA_MIN_BATCH_SIZE


def _score_actions_numba_batch(
    context: GameContext,
    *,
    profile: ScoringProfile | None = None,
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None,
) -> tuple[CandidateAction, ...]:
    if not _HAS_NUMBA_BACKEND or model_score_fn is not None:
        return _score_actions_python_batch(context, profile=profile, model_score_fn=model_score_fn)

    profile = profile or _profile_for_context(context)
    action_codes, has_named_source, known_removal, visible_monsters, has_visible_opponent_board = (
        _build_kernel_inputs(context)
    )
    scores = _score_kernel_numba(
        np.asarray(action_codes, dtype=np.int64),
        np.asarray(has_named_source, dtype=np.int64),
        np.asarray(known_removal, dtype=np.int64),
        visible_monsters,
        has_visible_opponent_board,
        profile.pass_score,
        profile.base_action_penalty,
        profile.activation_score,
        profile.visible_threat_removal_bonus,
        profile.visible_monster_bonus,
    )
    return tuple(
        replace(action, score=float(scores[index]))
        for index, action in enumerate(context.legal_actions)
    )


def _profile_for_context(context: GameContext) -> ScoringProfile:
    decision_point = context.decision_point
    if decision_point is not None and decision_point.scoring_profile is not None:
        return decision_point.scoring_profile
    return ScoringProfile()


def score_actions(
    context: GameContext,
    *,
    profile: ScoringProfile | None = None,
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None,
) -> tuple[CandidateAction, ...]:
    if _can_use_numba(context) and model_score_fn is None:
        return _score_actions_numba_batch(context, profile=profile)
    return _score_actions_python_batch(context, profile=profile, model_score_fn=model_score_fn)


def _score_action(
    context: GameContext,
    action: CandidateAction,
    *,
    profile: ScoringProfile | None = None,
    model_score_fn: Callable[[GameContext, CandidateAction], float | None] | None = None,
) -> CandidateAction:
    profile = profile or _profile_for_context(context)
    score = _base_score(action, profile=profile)

    if action.action_type is ActionType.ACTIVATE:
        score += _activation_score(context, action, profile=profile)
    elif action.action_type is ActionType.SUMMON:
        score += _solo_state_bonus(context, action, profile=profile)
    elif action.action_type is ActionType.ATTACK:
        score += _solo_state_bonus(context, action, profile=profile)
    elif action.action_type is ActionType.SET:
        score += _solo_state_bonus(context, action, profile=profile)

    if model_score_fn is not None:
        try:
            model_bonus = model_score_fn(context, action)
        except Exception:
            model_bonus = None
        if model_bonus is not None:
            score += float(model_bonus)

    return replace(action, score=score)


def _base_score(action: CandidateAction, *, profile: ScoringProfile) -> float:
    if action.action_type is ActionType.PASS:
        return profile.pass_score
    return profile.base_action_penalty


def _activation_score(
    context: GameContext,
    action: CandidateAction,
    *,
    profile: ScoringProfile,
) -> float:
    source_card = action.source_card
    if source_card is None or not source_card.name:
        return 0.0

    score = profile.activation_score
    if source_card.name in {
        "Dark Hole",
        "Lightning Storm",
        "Mirror Force",
        "Raigeki",
        "Torrential Tribute",
    }:
        visible_monsters = len(context.opponent_field.monster_zones)
        if visible_monsters:
            score += profile.visible_threat_removal_bonus
            score += visible_monsters * profile.visible_monster_bonus
    return score


def _solo_state_bonus(
    context: GameContext,
    action: CandidateAction,
    *,
    profile: ScoringProfile,
) -> float:
    feature_bundle = extract_visible_state_features(context, action)
    board_state = feature_bundle.board_state

    if action.action_type is ActionType.SUMMON and board_state.has_visible_opponent_board:
        return profile.visible_monster_bonus
    if action.action_type is ActionType.ATTACK and board_state.opponent_monsters > 0:
        return profile.visible_monster_bonus
    if action.action_type is ActionType.SET and board_state.has_visible_opponent_board:
        return profile.visible_monster_bonus * 0.5
    return 0.0