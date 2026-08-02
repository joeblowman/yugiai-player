from __future__ import annotations

import importlib
from collections.abc import Callable
from dataclasses import dataclass
from numbers import Real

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


@dataclass(slots=True)
class _PlanningFixture:
    transitions: dict[int, dict[str, GameContext]]
    terminal_scores: dict[int, float]

    def transition(self, context: GameContext, action: CandidateAction) -> GameContext:
        next_context = self.transitions.get(id(context), {}).get(action.action_id)
        if next_context is None:
            return context.with_legal_actions(())
        return next_context

    def evaluate(self, context: GameContext) -> float:
        return self.terminal_scores.get(id(context), 0.0)


def _generate_plan(
    initial_context: GameContext,
    transition_fn: Callable[[GameContext, CandidateAction], GameContext],
    evaluate_fn: Callable[[GameContext], float],
    *,
    max_depth: int,
    determinized_candidates: tuple[GameContext, ...] | None = None,
):
    try:
        search = importlib.import_module("planning.search")
    except ModuleNotFoundError as exc:
        raise AssertionError("planning.search.generate_plan is not implemented yet") from exc

    generate_plan = getattr(search, "generate_plan", None)
    if generate_plan is None:
        pytest.fail("planning.search.generate_plan is not implemented yet")

    try:
        return generate_plan(
            initial_context=initial_context,
            transition_fn=transition_fn,
            evaluate_fn=evaluate_fn,
            max_depth=max_depth,
            determinized_candidates=determinized_candidates,
        )
    except TypeError:
        return generate_plan(
            initial_context,
            transition_fn,
            evaluate_fn,
            max_depth=max_depth,
            determinized_candidates=determinized_candidates,
        )


def _extract_step_action_ids(plan: object) -> tuple[str, ...]:
    if plan is None:
        return ()

    steps = getattr(plan, "steps", plan)
    if not isinstance(steps, (tuple, list)):
        pytest.fail("planner result must expose an ordered `steps` sequence")

    action_ids: list[str] = []
    for step in steps:
        if isinstance(step, CandidateAction):
            action_ids.append(step.action_id)
            continue
        action_id = getattr(step, "action_id", None)
        if isinstance(action_id, str):
            action_ids.append(action_id)
            continue
        action = getattr(step, "action", None)
        nested_action_id = getattr(action, "action_id", None)
        if isinstance(nested_action_id, str):
            action_ids.append(nested_action_id)
            continue
        pytest.fail("each plan step must expose a CandidateAction with action_id")

    return tuple(action_ids)


def _projected_score(plan: object) -> float:
    score = getattr(plan, "projected_score", None)
    if isinstance(score, Real):
        return float(score)
    pytest.fail("planner result must expose numeric `projected_score`")


def test_generate_plan_prefers_two_step_setup_combo_over_best_single_step() -> None:
    setup_combo = CandidateAction(
        action_id="activate-dragon-shrine",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            41620959,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Dragon Shrine",
        ),
    )
    immediate_pressure = CandidateAction(
        action_id="summon-luster-dragon",
        action_type=ActionType.SUMMON,
        source_card=_card(
            11091375,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Luster Dragon",
        ),
    )
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    initial_context = GameContext.from_visible_state(
        self_field=FieldState(
            hand=(setup_combo.source_card, immediate_pressure.source_card),
            hand_count=2,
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
            ),
            hand_count=2,
        ),
        legal_actions=(setup_combo, immediate_pressure, pass_action),
    )

    revive_combo = CandidateAction(
        action_id="activate-monster-reborn",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            83764719,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Monster Reborn",
        ),
    )
    attack_now = CandidateAction(
        action_id="attack-with-luster-dragon",
        action_type=ActionType.ATTACK,
        source_card=_card(
            11091375,
            controller=Seat.PLAYER_1,
            location="MONSTER",
            sequence=0,
            name="Luster Dragon",
        ),
    )
    combo_context = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(revive_combo, pass_action),
    )
    pressure_context = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=2),
        legal_actions=(attack_now, pass_action),
    )

    combo_terminal = GameContext.from_visible_state(
        self_field=FieldState(
            monster_zones=(
                _card(
                    89631139,
                    controller=Seat.PLAYER_1,
                    location="MONSTER",
                    sequence=0,
                    name="Blue-Eyes White Dragon",
                ),
            )
        ),
        opponent_field=FieldState(monster_zones=()),
    )
    pressure_terminal = GameContext.from_visible_state(
        self_field=FieldState(
            monster_zones=(
                _card(
                    11091375,
                    controller=Seat.PLAYER_1,
                    location="MONSTER",
                    sequence=0,
                    name="Luster Dragon",
                ),
            )
        ),
        opponent_field=FieldState(monster_zones=()),
    )
    pass_terminal = GameContext.from_visible_state(
        self_field=FieldState(),
        opponent_field=FieldState(monster_zones=()),
    )

    fixture = _PlanningFixture(
        transitions={
            id(initial_context): {
                setup_combo.action_id: combo_context,
                immediate_pressure.action_id: pressure_context,
                pass_action.action_id: pass_terminal,
            },
            id(combo_context): {
                revive_combo.action_id: combo_terminal,
                pass_action.action_id: pass_terminal,
            },
            id(pressure_context): {
                attack_now.action_id: pressure_terminal,
                pass_action.action_id: pass_terminal,
            },
        },
        terminal_scores={
            id(combo_terminal): 9.0,
            id(pressure_terminal): 4.0,
            id(pass_terminal): 0.0,
        },
    )

    immediate_single_step_heuristic = {
        setup_combo.action_id: 0.1,
        immediate_pressure.action_id: 1.0,
        pass_action.action_id: 0.0,
    }
    greedy_first_action = max(
        initial_context.legal_actions,
        key=lambda action: immediate_single_step_heuristic[action.action_id],
    )

    plan = _generate_plan(
        initial_context,
        fixture.transition,
        fixture.evaluate,
        max_depth=2,
    )

    assert greedy_first_action.action_id == "summon-luster-dragon"
    assert _extract_step_action_ids(plan)[:2] == (
        "activate-dragon-shrine",
        "activate-monster-reborn",
    )
    assert _projected_score(plan) > fixture.terminal_scores[id(pressure_terminal)]


def test_generate_plan_uses_best_projected_path_for_same_first_action_across_information_set_contexts() -> None:
    setup = CandidateAction(action_id="setup", action_type=ActionType.ACTIVATE)
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    finish_a = CandidateAction(action_id="finish-a", action_type=ActionType.ACTIVATE)
    finish_b = CandidateAction(action_id="finish-b", action_type=ActionType.ACTIVATE)

    initial_context = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(setup, pass_action),
    )
    context_a = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(setup, pass_action),
    )
    context_b = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(setup, pass_action),
    )
    after_setup_a = GameContext.from_visible_state(
        self_field=FieldState(hand_count=0),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(finish_a, pass_action),
    )
    after_setup_b = GameContext.from_visible_state(
        self_field=FieldState(hand_count=0),
        opponent_field=FieldState(hand_count=1),
        legal_actions=(finish_b, pass_action),
    )
    terminal_a = GameContext.from_visible_state(self_field=FieldState(), opponent_field=FieldState())
    terminal_b = GameContext.from_visible_state(self_field=FieldState(), opponent_field=FieldState())

    fixture = _PlanningFixture(
        transitions={
            id(context_a): {setup.action_id: after_setup_a, pass_action.action_id: terminal_a},
            id(context_b): {setup.action_id: after_setup_b, pass_action.action_id: terminal_a},
            id(after_setup_a): {finish_a.action_id: terminal_a, pass_action.action_id: terminal_a},
            id(after_setup_b): {finish_b.action_id: terminal_b, pass_action.action_id: terminal_a},
        },
        terminal_scores={
            id(terminal_a): 4.0,
            id(terminal_b): 9.0,
        },
    )

    plan = _generate_plan(
        initial_context,
        fixture.transition,
        fixture.evaluate,
        max_depth=2,
        determinized_candidates=(context_a, context_b),
    )

    assert _extract_step_action_ids(plan) == ("setup", "finish-b")
    assert _projected_score(plan) == 9.0


def test_generate_plan_picks_order_sensitive_two_card_sequence() -> None:
    droplet_first = CandidateAction(
        action_id="activate-forbidden-droplet",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            24299458,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Forbidden Droplet",
        ),
    )
    raigeki_first = CandidateAction(
        action_id="activate-raigeki-now",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            12580477,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Raigeki",
        ),
    )
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    initial_context = GameContext.from_visible_state(
        self_field=FieldState(
            hand=(droplet_first.source_card, raigeki_first.source_card), hand_count=2
        ),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    46986414,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Borreload Savage Dragon",
                ),
            ),
            hand_count=1,
        ),
        legal_actions=(droplet_first, raigeki_first, pass_action),
    )

    raigeki_cleanup = CandidateAction(
        action_id="activate-raigeki-cleanup",
        action_type=ActionType.ACTIVATE,
        source_card=raigeki_first.source_card,
    )
    droplet_after_raigeki = CandidateAction(
        action_id="activate-forbidden-droplet-after-raigeki",
        action_type=ActionType.ACTIVATE,
        source_card=droplet_first.source_card,
    )

    after_droplet = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(monster_zones=(), hand_count=1),
        legal_actions=(raigeki_cleanup, pass_action),
    )
    after_raigeki = GameContext.from_visible_state(
        self_field=FieldState(hand_count=1),
        opponent_field=FieldState(monster_zones=(), hand_count=1),
        legal_actions=(droplet_after_raigeki, pass_action),
    )

    best_terminal = GameContext.from_visible_state(
        self_field=FieldState(),
        opponent_field=FieldState(hand_count=0),
    )
    weak_terminal = GameContext.from_visible_state(
        self_field=FieldState(),
        opponent_field=FieldState(hand_count=1),
    )
    pass_terminal = GameContext.from_visible_state(
        self_field=FieldState(), opponent_field=FieldState()
    )

    fixture = _PlanningFixture(
        transitions={
            id(initial_context): {
                droplet_first.action_id: after_droplet,
                raigeki_first.action_id: after_raigeki,
                pass_action.action_id: pass_terminal,
            },
            id(after_droplet): {
                raigeki_cleanup.action_id: best_terminal,
                pass_action.action_id: pass_terminal,
            },
            id(after_raigeki): {
                droplet_after_raigeki.action_id: weak_terminal,
                pass_action.action_id: pass_terminal,
            },
        },
        terminal_scores={
            id(best_terminal): 8.0,
            id(weak_terminal): 2.0,
            id(pass_terminal): 0.0,
        },
    )

    plan = _generate_plan(
        initial_context,
        fixture.transition,
        fixture.evaluate,
        max_depth=2,
    )

    assert _extract_step_action_ids(plan)[:2] == (
        "activate-forbidden-droplet",
        "activate-raigeki-cleanup",
    )
    assert _projected_score(plan) == fixture.terminal_scores[id(best_terminal)]