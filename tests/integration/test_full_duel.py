from __future__ import annotations

from dataclasses import dataclass

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.decision_point import DecisionPoint
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.lobby_session import LobbyStatus
from models.types import (
    ActionType,
    DecisionKind,
    DuelPhase,
    DuelStatus,
    FieldState,
    RoomInfo,
    Seat,
    TurnOwner,
)
from protocol.session import ProtocolSession


@dataclass(slots=True)
class ScriptedRoom:
    decision_points: tuple[DecisionPoint, ...]
    terminal_status: DuelStatus


class ScriptedProtocolClient:
    def __init__(self, room: ScriptedRoom) -> None:
        self.room = room
        self.joined = False
        self.closed = False
        self.sent_messages: list[tuple[int, bytes]] = []

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info
        self.joined = True

    def send_message(self, message_id: int, payload: bytes = b"") -> None:
        self.sent_messages.append((message_id, payload))

    def close(self) -> None:
        self.closed = True


class ScriptedEngineBackend:
    def __init__(self, room: ScriptedRoom) -> None:
        self.room = room
        self.submitted_actions: list[str] = []

    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return (CandidateAction(action_id="pass", action_type=ActionType.PASS),)

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del context
        self.submitted_actions.append(action.action_id)
        return None

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def test_full_duel_completes_against_a_scripted_room() -> None:
    room_info = RoomInfo(host="127.0.0.1", port=7911, room_name="recorded-room")
    duel_session = DuelSession(
        session_id="session-001",
        room_info=room_info,
        seat=Seat.PLAYER_1,
        phase=DuelPhase.MAIN1,
        turn_owner=TurnOwner.SELF,
    )
    scripted_room = ScriptedRoom(
        decision_points=(
            DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
            DecisionPoint(kind=DecisionKind.CHAIN_RESPONSE),
        ),
        terminal_status=DuelStatus.ENDED_WIN,
    )
    client = ScriptedProtocolClient(scripted_room)
    engine = EngineBinding(backend=ScriptedEngineBackend(scripted_room))
    session = ProtocolSession(client=client, engine=engine, duel_session=duel_session)
    for status in (LobbyStatus.JOINED, LobbyStatus.READY, LobbyStatus.AWAITING_START):
        duel_session.lobby_session.transition_status(status)

    session.connect()

    self_field = FieldState(hand=())
    opponent_field = FieldState(hand_count=2, face_down_count=1)

    for decision_point in scripted_room.decision_points:
        context = session.update_context(
            self_field=self_field,
            opponent_field=opponent_field,
            decision_point=decision_point,
        )
        legal_actions = engine.query_legal_actions(context)
        assert legal_actions, "scripted room must expose at least one legal action"
        session.submit_candidate_action(legal_actions[0])

    duel_session.end(scripted_room.terminal_status)
    session.disconnect()

    assert client.joined is True
    assert client.closed is True
    assert duel_session.status == DuelStatus.ENDED_WIN
    assert duel_session.ended_at is not None
    assert len(client.sent_messages) == 2
    assert engine._backend.submitted_actions == ["pass", "pass"]
