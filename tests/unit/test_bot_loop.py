from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

from cli.bot_loop import BotDecisionLoop, initiate_lobby_handshake
from common.logging import format_action_label
from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.room_connection_info import RoomConnectionInfo
from models.scoring_profile import ScoringProfile
from models.types import (
    ActionType,
    CardRef,
    DecisionKind,
    DuelPhase,
    DuelStatus,
    FieldState,
    RoomInfo,
    Seat,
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
    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info

    def close(self) -> None:
        pass

    def send_message(self, message_id: int, payload: bytes = b"") -> None:
        del message_id, payload


class _StubBackend:
    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        if context.legal_actions:
            return context.legal_actions
        return (CandidateAction(action_id="pass", action_type=ActionType.PASS),)

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del action, context
        return None

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def _make_session(
    status: DuelStatus = DuelStatus.CONNECTING, phase: DuelPhase = DuelPhase.DRAW
) -> ProtocolSession:
    duel_session = DuelSession(
        session_id="session-001",
        room_info=RoomInfo(host="127.0.0.1", port=7911),
        seat=Seat.PLAYER_1,
        phase=phase,
        status=status,
    )
    return ProtocolSession(
        client=_StubClient(),
        engine=EngineBinding(backend=_StubBackend()),
        duel_session=duel_session,
    )


def test_bot_loop_logs_join_phase_change_and_terminal_result(caplog) -> None:
    session = _make_session(status=DuelStatus.ENDED_WIN, phase=DuelPhase.DRAW)
    decision_points = (
        DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
        DecisionPoint(kind=DecisionKind.ATTACK_DECLARATION),
    )
    loop = BotDecisionLoop(session=session)

    def context_provider(decision_point: DecisionPoint) -> GameContext:
        if decision_point.kind is DecisionKind.MAIN_PHASE_ACTION:
            session.duel_session.phase = DuelPhase.MAIN1
        else:
            session.duel_session.phase = DuelPhase.BATTLE

        return session.update_context(
            self_field=FieldState(),
            opponent_field=FieldState(),
            decision_point=decision_point,
        )

    with caplog.at_level(logging.INFO, logger="cli.bot_loop"):
        submitted_actions = loop.run(decision_points, context_provider)

    assert len(submitted_actions) == 2
    assert "joined duel session session-001 as PLAYER_1 at phase DRAW" in caplog.text
    assert "duel phase changed: DRAW -> MAIN1" in caplog.text
    assert "duel phase changed: MAIN1 -> BATTLE" in caplog.text
    assert "duel ended with status ENDED_WIN" in caplog.text


def test_bot_loop_logs_readable_card_names_and_fallback_behavior(caplog) -> None:
    session = _make_session(status=DuelStatus.ACTIVE, phase=DuelPhase.MAIN1)
    loop = BotDecisionLoop(session=session)
    decision_point = DecisionPoint(
        kind=DecisionKind.MAIN_PHASE_ACTION,
        scoring_profile=ScoringProfile(pass_score=0.5),
    )
    context = session.update_context(
        self_field=FieldState(),
        opponent_field=FieldState(monster_zones=()),
        legal_actions=(
            CandidateAction(
                action_id="activate-mirror-force",
                action_type=ActionType.ACTIVATE,
                source_card=_card(
                    44095762,
                    controller=Seat.PLAYER_1,
                    location="SPELL_TRAP",
                    name="Mirror Force",
                ),
            ),
            CandidateAction(action_id="pass", action_type=ActionType.PASS),
        ),
        decision_point=decision_point,
    )

    with caplog.at_level(logging.DEBUG, logger="cli.bot_loop"):
        loop._log_decision_choice(context, context.legal_actions[1], reason="fallback")

    assert format_action_label(context.legal_actions[1]) == "pass"
    assert "decision fallback" in caplog.text
    assert "Mirror Force" not in caplog.text
    assert "decision trace" in caplog.text


def test_bot_loop_uses_planner_for_multi_step_eligible_decision_within_budget(monkeypatch) -> None:
    session = _make_session(status=DuelStatus.ACTIVE, phase=DuelPhase.MAIN1)
    loop = BotDecisionLoop(session=session)
    planned_action = CandidateAction(action_id="activate-combo", action_type=ActionType.ACTIVATE)
    fallback_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    decision_point = DecisionPoint(
        kind=DecisionKind.MAIN_PHASE_ACTION,
        deadline=utc_now() + timedelta(seconds=1),
    )

    def context_provider(current_decision_point: DecisionPoint) -> GameContext:
        return session.update_context(
            self_field=FieldState(),
            opponent_field=FieldState(),
            legal_actions=(planned_action, fallback_action),
            decision_point=current_decision_point,
        )

    def fake_generate_plan(*args, **kwargs):
        del args, kwargs

        class _Plan:
            steps = (planned_action,)

        return _Plan()

    monkeypatch.setattr("cli.bot_loop.generate_plan", fake_generate_plan)

    submitted_actions = loop.run((decision_point,), context_provider)

    assert len(submitted_actions) == 1
    assert submitted_actions[0].action_id == planned_action.action_id


def test_bot_loop_falls_back_to_single_step_when_planning_budget_would_be_exceeded(
    monkeypatch,
) -> None:
    session = _make_session(status=DuelStatus.ACTIVE, phase=DuelPhase.MAIN1)
    loop = BotDecisionLoop(session=session)
    stronger_single_step_action = CandidateAction(
        action_id="activate-raigeki",
        action_type=ActionType.ACTIVATE,
    )
    weaker_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    decision_point = DecisionPoint(
        kind=DecisionKind.MAIN_PHASE_ACTION,
        deadline=utc_now() - timedelta(milliseconds=1),
    )

    def context_provider(current_decision_point: DecisionPoint) -> GameContext:
        return session.update_context(
            self_field=FieldState(),
            opponent_field=FieldState(monster_zones=()),
            legal_actions=(stronger_single_step_action, weaker_action),
            decision_point=current_decision_point,
        )

    def unexpected_generate_plan(*args, **kwargs):
        del args, kwargs
        raise AssertionError("planner should not be called when no budget remains")

    monkeypatch.setattr("cli.bot_loop.generate_plan", unexpected_generate_plan)

    submitted_actions = loop.run((decision_point,), context_provider)

    assert len(submitted_actions) == 1
    assert submitted_actions[0].action_id == weaker_action.action_id


def test_bot_loop_falls_back_to_single_step_when_plan_is_not_better_than_single_step(
    monkeypatch,
) -> None:
    session = _make_session(status=DuelStatus.ACTIVE, phase=DuelPhase.MAIN1)
    loop = BotDecisionLoop(session=session)
    planned_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    stronger_single_step_action = CandidateAction(
        action_id="activate-raigeki",
        action_type=ActionType.ACTIVATE,
        source_card=_card(
            12580477,
            controller=Seat.PLAYER_1,
            location="HAND",
            name="Raigeki",
        ),
    )
    decision_point = DecisionPoint(
        kind=DecisionKind.MAIN_PHASE_ACTION,
        deadline=utc_now() + timedelta(seconds=1),
    )

    def context_provider(current_decision_point: DecisionPoint) -> GameContext:
        return session.update_context(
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
            legal_actions=(planned_action, stronger_single_step_action),
            decision_point=current_decision_point,
        )

    def fake_generate_plan(*args, **kwargs):
        del args, kwargs

        class _Plan:
            steps = (planned_action,)
            projected_score = -1.0

        return _Plan()

    monkeypatch.setattr("cli.bot_loop.generate_plan", fake_generate_plan)

    submitted_actions = loop.run((decision_point,), context_provider)

    assert len(submitted_actions) == 1
    assert submitted_actions[0].action_id == stronger_single_step_action.action_id


def test_bot_loop_falls_back_to_single_step_when_planner_errors(monkeypatch) -> None:
    session = _make_session(status=DuelStatus.ACTIVE, phase=DuelPhase.MAIN1)
    loop = BotDecisionLoop(session=session)
    scored_action = CandidateAction(action_id="activate-raigeki", action_type=ActionType.ACTIVATE)
    pass_action = CandidateAction(action_id="pass", action_type=ActionType.PASS)
    decision_point = DecisionPoint(
        kind=DecisionKind.MAIN_PHASE_ACTION,
        deadline=utc_now() + timedelta(seconds=1),
    )

    def context_provider(current_decision_point: DecisionPoint) -> GameContext:
        return session.update_context(
            self_field=FieldState(),
            opponent_field=FieldState(monster_zones=()),
            legal_actions=(scored_action, pass_action),
            decision_point=current_decision_point,
        )

    def failing_generate_plan(*args, **kwargs):
        del args, kwargs
        raise RuntimeError("boom")

    monkeypatch.setattr("cli.bot_loop.generate_plan", failing_generate_plan)

    submitted_actions = loop.run((decision_point,), context_provider)

    assert len(submitted_actions) == 1
    assert submitted_actions[0].action_id == pass_action.action_id


class _HandshakeSession:
    def __init__(self, *, client: object, engine: object, duel_session: object) -> None:
        self.client = client
        self.engine = engine
        self.duel_session = duel_session
        self.connected_with: RoomConnectionInfo | None = None

    def connect(self, connection_info: RoomConnectionInfo) -> None:
        self.connected_with = connection_info


def _connection_info(name: str) -> RoomConnectionInfo:
    return RoomConnectionInfo(
        host="127.0.0.1",
        port=7911,
        room_password="room",
        protocol_version=4961,
        display_name=name,
        deck_selection=f"{name}.ydk",
    )


def test_lobby_handshake_returns_failure_reason() -> None:
    class AbortingSession(_HandshakeSession):
        def connect(self, connection_info: RoomConnectionInfo) -> None:
            super().connect(connection_info)
            self.duel_session.lobby_session.abort("seat unavailable")

    outcome = initiate_lobby_handshake(
        _connection_info("failure"),
        timeout_seconds=1.0,
        client_factory=lambda **kwargs: kwargs,
        engine_factory=object,
        session_factory=AbortingSession,
        session_id_factory=lambda: "failure-session",
    )

    assert outcome.succeeded is False
    assert outcome.failure_reason == "seat unavailable"


def test_concurrent_lobby_handshakes_construct_independent_runtime_objects() -> None:
    barrier = threading.Barrier(2)

    class ConcurrentSession(_HandshakeSession):
        def connect(self, connection_info: RoomConnectionInfo) -> None:
            super().connect(connection_info)
            barrier.wait(timeout=2.5)

    def launch(index: int):
        return initiate_lobby_handshake(
            _connection_info(f"seat-{index}"),
            timeout_seconds=1.0,
            client_factory=lambda **kwargs: {"index": index, **kwargs},
            engine_factory=object,
            session_factory=ConcurrentSession,
            session_id_factory=lambda: f"session-{index}",
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(launch, range(2)))

    first, second = (outcome.session for outcome in outcomes)
    assert all(outcome.succeeded for outcome in outcomes)
    assert first is not second
    assert first.client is not second.client
    assert first.engine is not second.engine
    assert first.duel_session is not second.duel_session
    assert first.duel_session.session_id == "session-0"
    assert second.duel_session.session_id == "session-1"
    assert first.connected_with.display_name == "seat-0"
    assert second.connected_with.display_name == "seat-1"
