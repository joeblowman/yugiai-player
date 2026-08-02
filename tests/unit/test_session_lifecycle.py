from __future__ import annotations

import pytest

from engine.binding import EngineBinding
from engine.session_lifecycle import SessionLifecycle
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.lobby_session import LobbyStatus
from models.types import ActionType, DecisionKind, DuelPhase, DuelStatus, FieldState, RoomInfo, Seat
from protocol.session import ProtocolSession


def _make_session(status: DuelStatus = DuelStatus.CONNECTING) -> DuelSession:
    return DuelSession(
        session_id="session-001",
        room_info=RoomInfo(host="127.0.0.1", port=7911),
        seat=Seat.PLAYER_1,
        phase=DuelPhase.DRAW,
        status=status,
    )


def _ready_lobby(session: DuelSession) -> None:
    for status in (LobbyStatus.JOINED, LobbyStatus.READY, LobbyStatus.AWAITING_START):
        session.lobby_session.transition_status(status)


def test_session_lifecycle_connects_then_ends_with_terminal_status() -> None:
    duel_session = _make_session()
    lifecycle = SessionLifecycle(duel_session=duel_session)
    _ready_lobby(duel_session)

    lifecycle.connect()
    lifecycle.end(DuelStatus.ENDED_WIN)

    assert duel_session.status == DuelStatus.ENDED_WIN
    assert duel_session.ended_at is not None


def test_session_lifecycle_aborts_from_connecting() -> None:
    duel_session = _make_session()
    lifecycle = SessionLifecycle(duel_session=duel_session)

    lifecycle.abort()

    assert duel_session.status == DuelStatus.ABORTED
    assert duel_session.ended_at is not None


def test_session_lifecycle_rejects_invalid_transition() -> None:
    duel_session = _make_session(status=DuelStatus.ENDED_WIN)
    lifecycle = SessionLifecycle(duel_session=duel_session)

    with pytest.raises(ValueError, match="invalid duel status transition"):
        lifecycle.connect()


class _StubClient:
    def __init__(self) -> None:
        self.closed = False

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info

    def close(self) -> None:
        self.closed = True

    def send_message(self, message_id: int, payload: bytes = b"") -> None:
        del message_id, payload


class _StubBackend:
    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return (CandidateAction(action_id="pass", action_type=ActionType.PASS),)

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del action, context
        return None

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def test_protocol_session_disconnect_aborts_and_clears_transient_state() -> None:
    duel_session = _make_session()
    client = _StubClient()
    session = ProtocolSession(
        client=client, engine=EngineBinding(backend=_StubBackend()), duel_session=duel_session
    )
    _ready_lobby(duel_session)

    session.connect()
    session.update_context(
        self_field=FieldState(hand=()),
        opponent_field=FieldState(hand_count=1),
        decision_point=DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
    )

    session.disconnect()

    assert client.closed is True
    assert duel_session.status == DuelStatus.ABORTED
    assert duel_session.ended_at is not None
    assert session.current_context is None
    assert session._last_decision_point is None
