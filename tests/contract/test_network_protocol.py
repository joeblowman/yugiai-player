from __future__ import annotations

import socket
import struct

import pytest

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.game_context import GameContext
from models.types import ActionType, FieldState, RoomInfo
from protocol.client import (
    CtosMessage,
    ProtocolClient,
    ProtocolClientError,
    ProtocolMessage,
    StocMessage,
)
from protocol.session import ProtocolSession


class FakeSocket:
    def __init__(self, recv_chunks: list[bytes] | None = None) -> None:
        self.recv_chunks = list(recv_chunks or [])
        self.sent_packets: list[bytes] = []
        self.timeout: float | None = None
        self.shutdown_calls: list[int] = []
        self.closed = False

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout

    def sendall(self, data: bytes) -> None:
        self.sent_packets.append(data)

    def recv(self, size: int) -> bytes:
        if not self.recv_chunks:
            return b""
        chunk = self.recv_chunks.pop(0)
        if len(chunk) > size:
            self.recv_chunks.insert(0, chunk[size:])
            return chunk[:size]
        return chunk

    def shutdown(self, how: int) -> None:
        self.shutdown_calls.append(how)

    def close(self) -> None:
        self.closed = True


def test_join_room_uses_room_info_and_socket_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    room_info = RoomInfo(host="127.0.0.1", port=7911)
    fake_socket = FakeSocket()

    def fake_create_connection(
        address: tuple[str, int], timeout: float | None = None
    ) -> FakeSocket:
        assert address == (room_info.host, room_info.port)
        assert timeout == pytest.approx(3.5)
        return fake_socket

    monkeypatch.setattr(socket, "create_connection", fake_create_connection)

    client = ProtocolClient(room_info=room_info, timeout_seconds=3.5)

    client.join_room()

    assert client.is_connected is True
    assert fake_socket.timeout == pytest.approx(3.5)


def test_outbound_message_framing_prepends_length_and_message_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_socket = FakeSocket()
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: fake_socket)

    client = ProtocolClient(RoomInfo(host="127.0.0.1", port=7911))
    client.join_room()

    client.send_message(0x2A, b"abc")

    assert fake_socket.sent_packets == [struct.pack("<H", 4) + struct.pack("<B", 0x2A) + b"abc"]


def test_outbound_ctos_message_uses_catalogue_id(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_socket = FakeSocket()
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: fake_socket)

    client = ProtocolClient(RoomInfo(host="127.0.0.1", port=7911))
    client.join_room()

    client.send_ctos(CtosMessage.Response, struct.pack("<i", -1))

    assert fake_socket.sent_packets == [
        struct.pack("<H", 5) + struct.pack("<B", int(CtosMessage.Response)) + struct.pack("<i", -1)
    ]


def test_inbound_event_framing_decodes_length_and_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    payload = struct.pack("<B", int(StocMessage.JoinGame)) + b"inbound"
    fake_socket = FakeSocket(
        recv_chunks=[struct.pack("<H", len(payload)), payload[:2], payload[2:5], payload[5:]]
    )
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: fake_socket)

    client = ProtocolClient(RoomInfo(host="127.0.0.1", port=7911))
    client.join_room()

    message = client.receive_message()

    assert message == ProtocolMessage(message_id=int(StocMessage.JoinGame), payload=b"inbound")
    assert message.stoc_message == StocMessage.JoinGame


def test_receive_message_rejects_packet_without_message_id(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_socket = FakeSocket(recv_chunks=[struct.pack("<H", 0)])
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: fake_socket)

    client = ProtocolClient(RoomInfo(host="127.0.0.1", port=7911))
    client.join_room()

    with pytest.raises(ProtocolClientError, match="received an empty packet"):
        client.receive_message()


def test_receive_packet_rejects_empty_payload(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_socket = FakeSocket(recv_chunks=[struct.pack("<H", 0)])
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: fake_socket)

    client = ProtocolClient(RoomInfo(host="127.0.0.1", port=7911))
    client.join_room()

    with pytest.raises(ProtocolClientError, match="received an empty packet"):
        client.receive_packet()


class _StubBackend:
    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return ()

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del action
        return context

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def test_protocol_session_serializes_candidate_action_as_le_int32_response() -> None:
    client = ProtocolClient()
    session = ProtocolSession(
        client=client,
        engine=EngineBinding(backend=_StubBackend()),
        duel_session=None,  # type: ignore[arg-type]
    )

    payload = session.serialize_candidate_action(
        CandidateAction(action_id="0x1234", action_type=ActionType.PASS)
    )

    assert payload == struct.pack("<i", 0x1234)


def test_protocol_session_submit_sends_exact_framed_ctos_response_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_socket = FakeSocket()
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: fake_socket)

    from models.decision_point import DecisionPoint
    from models.duel_session import DuelSession
    from models.types import DecisionKind, DuelPhase, DuelStatus, RoomInfo, Seat

    duel_session = DuelSession(
        session_id="session-001",
        room_info=RoomInfo(host="127.0.0.1", port=7911),
        seat=Seat.PLAYER_1,
        phase=DuelPhase.DRAW,
        status=DuelStatus.CONNECTING,
    )

    client = ProtocolClient(room_info=duel_session.room_info)
    client.join_room()

    session = ProtocolSession(
        client=client, engine=EngineBinding(backend=_StubBackend()), duel_session=duel_session
    )
    session.update_context(
        self_field=FieldState(),
        opponent_field=FieldState(),
        decision_point=DecisionPoint(kind=DecisionKind.MAIN_PHASE_ACTION),
    )

    session.submit_candidate_action(CandidateAction(action_id="-1", action_type=ActionType.PASS))

    assert fake_socket.sent_packets[-1] == struct.pack("<H", 5) + b"\x01" + struct.pack("<i", -1)


def test_server_error_reason_decodes_version_mismatch_payload_with_padding() -> None:
    payload = bytes((5, 0, 0, 0, 41, 0, 11, 0))

    reason = ProtocolSession._server_error_reason(payload)

    assert reason == (
        "server rejected lobby join: protocol version mismatch "
        "(server expects client 41.0 core 11.0)"
    )


def test_server_error_reason_decodes_deck_error_payload_with_padding() -> None:
    payload = bytes((2, 0, 0, 0, 6, 0, 0, 0))

    reason = ProtocolSession._server_error_reason(payload)

    assert reason == "server rejected submitted deck: invalid main deck size"