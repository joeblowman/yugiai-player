from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from cli.bot_loop import BotDecisionLoop
from engine.binding import EngineBinding
from evaluation.ranker import select_best_action
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.types import (
    ActionType,
    CardRef,
    DecisionKind,
    DuelPhase,
    FieldState,
    RoomInfo,
    Seat,
    TurnOwner,
    utc_now,
)
from protocol.session import ProtocolSession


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


class _StubClient:
    def __init__(self) -> None:
        self.sent_messages: list[tuple[int, bytes]] = []

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info

    def close(self) -> None:
        pass

    def send_message(self, message_id: int, payload: bytes = b"") -> None:
        self.sent_messages.append((message_id, payload))


@dataclass(slots=True)
class _TurnScenario:
    decision_points: tuple[DecisionPoint, ...]
    contexts: tuple[GameContext, ...]
    step_scores: dict[str, float]


class _TurnBackend:
    def __init__(self, scenario: _TurnScenario) -> None:
        self._scenario = scenario
        self.submitted_actions: list[str] = []

    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        return context.legal_actions

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del context
        self.submitted_actions.append(action.action_id)
        return None

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def _make_session(backend: _TurnBackend) -> ProtocolSession:
    duel_session = DuelSession(
        session_id="session-multi-step-quality",
        room_info=RoomInfo(host="127.0.0.1", port=7911, room_name="multi-step-room"),
        seat=Seat.PLAYER_1,
        phase=DuelPhase.MAIN1,
        turn_owner=TurnOwner.SELF,
    )
    return ProtocolSession(
        client=_StubClient(),
        engine=EngineBinding(backend=backend),
        duel_session=duel_session,
    )


def _context_provider_for(
    session: ProtocolSession,
    scenario: _TurnScenario,
):
    state = {"index": 0}

    def provider(decision_point: DecisionPoint) -> GameContext:
        index = state["index"]
        state["index"] = index + 1
        template = scenario.contexts[index]
        return session.update_context(
            self_field=template.self_field,
            opponent_field=template.opponent_field,
            chain_stack=template.chain_stack,
            legal_actions=template.legal_actions,
            decision_point=decision_point,
        )

    return provider


def _single_step_only_sequence(scenario: _TurnScenario) -> tuple[str, ...]:
    chosen: list[str] = []
    for context in scenario.contexts:
        best_action = select_best_action(context)
        if best_action is None:
            best_action = context.legal_actions[0]
        chosen.append(best_action.action_id)
    return tuple(chosen)


def _sequence_score(action_ids: tuple[str, ...], scenario: _TurnScenario) -> float:
    return sum(scenario.step_scores.get(action_id, 0.0) for action_id in action_ids)


def _build_turn_scenario() -> _TurnScenario:
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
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
    second_step_combo = CandidateAction(
        action_id="activate-raigeki",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            12580477,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Raigeki",
        ),
    )
    second_step_low_value = CandidateAction(
        action_id="activate-unknown",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            99999999,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Unmapped Card",
        ),
    )

    first_context = GameContext.from_visible_state(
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
    second_context = GameContext.from_visible_state(
        self_field=FieldState(
            hand=(second_step_combo.source_card, second_step_low_value.source_card),
            hand_count=2,
        ),
        opponent_field=FieldState(
            monster_zones=(
                _card(
                    46986414,
                    controller=Seat.PLAYER_2,
                    location="MONSTER",
                    sequence=0,
                    name="Dark Magician",
                ),
            ),
            hand_count=1,
        ),
        legal_actions=(second_step_combo, second_step_low_value, pass_action),
    )

    return _TurnScenario(
        decision_points=(
            DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
            DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
        ),
        contexts=(first_context, second_context),
        step_scores={
            # Sequence utility stays deterministic and separate from action-selection seams.
            setup_combo.action_id: 0.5,
            immediate_pressure.action_id: 0.2,
            second_step_combo.action_id: 4.0,
            second_step_low_value.action_id: 0.2,
            pass_action.action_id: 0.0,
            # Sequence-level value for taking the setup line first.
            "activate-dragon-shrine>activate-raigeki": 5.0,
        },
    )


def _effective_sequence_score(action_ids: tuple[str, ...], scenario: _TurnScenario) -> float:
    pair_key = ">".join(action_ids)
    pair_bonus = scenario.step_scores.get(pair_key, 0.0)
    return _sequence_score(action_ids, scenario) + pair_bonus


def test_bot_action_sequence_across_turn_matches_or_outperforms_single_step_only_baseline() -> None:
    scenario = _build_turn_scenario()

    backend = _TurnBackend(scenario)
    session = _make_session(backend)
    loop = BotDecisionLoop(session=session)
    chosen_actions = loop.run(
        scenario.decision_points,
        _context_provider_for(session, scenario),
    )
    chosen_sequence = tuple(action.action_id for action in chosen_actions)

    baseline_sequence = _single_step_only_sequence(scenario)

    assert backend.submitted_actions == list(chosen_sequence)
    assert _effective_sequence_score(chosen_sequence, scenario) >= _effective_sequence_score(
        baseline_sequence,
        scenario,
    )


def test_bot_uses_planner_on_multi_step_eligible_decision_point(monkeypatch) -> None:
    scenario = _build_turn_scenario()
    backend = _TurnBackend(scenario)
    session = _make_session(backend)
    loop = BotDecisionLoop(session=session)

    planned_first_action = scenario.contexts[0].legal_actions[0]
    decision_points = (
        DecisionPoint(
            kind=DecisionKind.MAIN_PHASE_ACTION,
            deadline=utc_now() + timedelta(seconds=1),
        ),
    )

    def fake_generate_plan(*args, **kwargs):
        del args, kwargs

        class _Plan:
            steps = (planned_first_action,)

        return _Plan()

    monkeypatch.setattr("cli.bot_loop.generate_plan", fake_generate_plan)

    chosen_actions = loop.run(decision_points, _context_provider_for(session, scenario))

    assert len(chosen_actions) == 1
    assert chosen_actions[0].action_id == planned_first_action.action_id


def test_bot_falls_back_to_single_step_when_planning_budget_expires(monkeypatch) -> None:
    scenario = _build_turn_scenario()
    backend = _TurnBackend(scenario)
    session = _make_session(backend)
    loop = BotDecisionLoop(session=session)
    decision_points = (
        DecisionPoint(
            kind=DecisionKind.MAIN_PHASE_ACTION,
            deadline=utc_now() - timedelta(milliseconds=1),
        ),
    )

    def unexpected_generate_plan(*args, **kwargs):
        del args, kwargs
        raise AssertionError("planner should be skipped when budget is exhausted")

    monkeypatch.setattr("cli.bot_loop.generate_plan", unexpected_generate_plan)

    chosen_actions = loop.run(decision_points, _context_provider_for(session, scenario))
    expected_fallback = select_best_action(scenario.contexts[0])

    assert len(chosen_actions) == 1
    assert expected_fallback is not None
    assert chosen_actions[0].action_id == expected_fallback.action_id
