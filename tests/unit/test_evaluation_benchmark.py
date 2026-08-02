from __future__ import annotations

import statistics
from dataclasses import dataclass
from time import perf_counter

from evaluation import scorer
from evaluation.default_policy import select_default_action
from evaluation.ranker import select_best_action
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.game_context import GameContext
from models.scoring_profile import ScoringProfile
from models.types import ActionType, CardRef, DecisionKind, FieldState, Seat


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


@dataclass(frozen=True, slots=True)
class BenchmarkScenario:
    name: str
    context: GameContext
    expected_action_id: str


def _scenario_suite() -> tuple[BenchmarkScenario, ...]:
    return (
        BenchmarkScenario(
            name="raigeki clears a visible monster board",
            context=GameContext.from_visible_state(
                self_field=FieldState(
                    hand=(
                        _card(
                            12580477,
                            controller=Seat.PLAYER_1,
                            location="HAND",
                            name="Raigeki",
                        ),
                    ),
                    hand_count=1,
                ),
                opponent_field=FieldState(
                    monster_zones=(
                        _card(
                            89631139,
                            controller=Seat.PLAYER_2,
                            location="MONSTER",
                            sequence=0,
                            name="Blue-Eyes White Dragon",
                        ),
                        _card(
                            46986414,
                            controller=Seat.PLAYER_2,
                            location="MONSTER",
                            sequence=1,
                            name="Dark Magician",
                        ),
                    ),
                ),
                legal_actions=(
                    CandidateAction(action_id="pass", action_type=ActionType.PASS),
                    CandidateAction(
                        action_id="activate-raigeki",
                        action_type=ActionType.ACTIVATE,
                        source_card=_card(
                            12580477,
                            controller=Seat.PLAYER_1,
                            location="HAND",
                            name="Raigeki",
                        ),
                    ),
                ),
            ),
            expected_action_id="activate-raigeki",
        ),
        BenchmarkScenario(
            name="mirror force beats a chain pass against a visible attacker",
            context=GameContext.from_visible_state(
                self_field=FieldState(
                    spell_trap_zones=(
                        _card(
                            44095762,
                            controller=Seat.PLAYER_1,
                            location="SPELL_TRAP",
                            sequence=2,
                            name="Mirror Force",
                        ),
                    ),
                    face_down_count=1,
                ),
                opponent_field=FieldState(
                    monster_zones=(
                        _card(
                            74677422,
                            controller=Seat.PLAYER_2,
                            location="MONSTER",
                            sequence=0,
                            name="Elemental HERO Neos",
                        ),
                    ),
                ),
                legal_actions=(
                    CandidateAction(action_id="chain-pass", action_type=ActionType.PASS),
                    CandidateAction(
                        action_id="activate-mirror-force",
                        action_type=ActionType.ACTIVATE,
                        source_card=_card(
                            44095762,
                            controller=Seat.PLAYER_1,
                            location="SPELL_TRAP",
                            sequence=2,
                            name="Mirror Force",
                        ),
                    ),
                ),
            ),
            expected_action_id="activate-mirror-force",
        ),
        BenchmarkScenario(
            name="unknown activation does not beat the legal default",
            context=GameContext.from_visible_state(
                self_field=FieldState(
                    hand=(
                        _card(
                            99999999,
                            controller=Seat.PLAYER_1,
                            location="HAND",
                            name="Unmapped Combo Card",
                        ),
                    ),
                    hand_count=1,
                ),
                opponent_field=FieldState(hand_count=2, face_down_count=2),
                legal_actions=(
                    CandidateAction(action_id="pass", action_type=ActionType.PASS),
                    CandidateAction(
                        action_id="activate-unknown",
                        action_type=ActionType.ACTIVATE,
                        source_card=_card(
                            99999999,
                            controller=Seat.PLAYER_1,
                            location="HAND",
                            name="Unmapped Combo Card",
                        ),
                    ),
                ),
            ),
            expected_action_id="pass",
        ),
    )


def _decision_quality(policy_name: str) -> int:
    wins = 0

    for scenario in _scenario_suite():
        if policy_name == "evaluated":
            selected_action = select_best_action(scenario.context)
        elif policy_name == "default":
            selected_action = select_default_action(scenario.context)
        else:
            raise ValueError(f"unsupported policy: {policy_name}")

        if selected_action is not None and selected_action.action_id == scenario.expected_action_id:
            wins += 1

    return wins


def _large_batch_context(action_count: int = 700) -> GameContext:
    actions: list[CandidateAction] = []
    for index in range(action_count):
        if index % 5 == 0:
            actions.append(CandidateAction(action_id=f"pass-{index}", action_type=ActionType.PASS))
        elif index % 5 in (1, 2):
            actions.append(
                CandidateAction(
                    action_id=f"activate-raigeki-{index}",
                    action_type=ActionType.ACTIVATE,
                    source_card=_card(
                        12580477,
                        controller=Seat.PLAYER_1,
                        location="HAND",
                        name="Raigeki",
                    ),
                )
            )
        elif index % 5 == 3:
            actions.append(
                CandidateAction(
                    action_id=f"activate-unknown-{index}",
                    action_type=ActionType.ACTIVATE,
                    source_card=_card(
                        99999999,
                        controller=Seat.PLAYER_1,
                        location="HAND",
                        name="Unmapped Combo Card",
                    ),
                )
            )
        else:
            actions.append(
                CandidateAction(action_id=f"summon-{index}", action_type=ActionType.SUMMON)
            )

    return GameContext.from_visible_state(
        self_field=FieldState(hand_count=2),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    89631139,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Blue-Eyes White Dragon",
                ),
                _card(
                    46986414,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=1,
                    name="Dark Magician",
                ),
            )
        ),
        legal_actions=tuple(actions),
    )


def _scores_by_action_id(actions: tuple[CandidateAction, ...]) -> dict[str, float]:
    return {action.action_id: action.score for action in actions}


def _median_runtime_seconds(function: object, context: GameContext, *, rounds: int) -> float:
    samples: list[float] = []
    for _ in range(5):
        start = perf_counter()
        for _ in range(rounds):
            function(context)
        samples.append(perf_counter() - start)
    return statistics.median(samples)


def test_evaluated_choice_quality_beats_the_legal_default_baseline() -> None:
    evaluated_wins = _decision_quality("evaluated")
    default_wins = _decision_quality("default")

    assert evaluated_wins == 3
    assert default_wins == 1
    assert evaluated_wins > default_wins


def test_scoring_profile_changes_ranking_for_visible_board() -> None:
    context = GameContext.from_visible_state(
        self_field=FieldState(),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    89631139,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Blue-Eyes White Dragon",
                ),
            )
        ),
        legal_actions=(
            CandidateAction(action_id="pass", action_type=ActionType.PASS),
            CandidateAction(action_id="summon", action_type=ActionType.SUMMON),
        ),
        decision_point=DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
    )

    low_bonus_best = select_best_action(context, profile=ScoringProfile(visible_monster_bonus=0.0))
    high_bonus_best = select_best_action(context, profile=ScoringProfile(visible_monster_bonus=1.0))

    assert low_bonus_best is not None
    assert high_bonus_best is not None
    assert low_bonus_best.action_id == "pass"
    assert high_bonus_best.action_id == "summon"


def test_batch_scoring_matches_between_python_and_numba_paths_when_available() -> None:
    context = _large_batch_context()

    python_scored = scorer._score_actions_python_batch(context)
    numba_scored = scorer._score_actions_numba_batch(context)

    assert _scores_by_action_id(python_scored) == _scores_by_action_id(numba_scored)


def test_numba_hot_loop_benchmark_evidence_for_large_batches() -> None:
    context = _large_batch_context()

    python_seconds = _median_runtime_seconds(
        scorer._score_actions_python_batch, context, rounds=300
    )
    numba_seconds = _median_runtime_seconds(scorer._score_actions_numba_batch, context, rounds=300)

    # Evidence capture: numba path should not be materially worse at steady-state for large batches.
    assert numba_seconds <= python_seconds * 1.10

    if scorer._HAS_NUMBA_BACKEND:
        # Warm up JIT first to measure steady-state runtime.
        scorer._score_actions_numba_batch(context)
        warmed_numba_seconds = _median_runtime_seconds(
            scorer._score_actions_numba_batch,
            context,
            rounds=300,
        )
        assert warmed_numba_seconds <= python_seconds