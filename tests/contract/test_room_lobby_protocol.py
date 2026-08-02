from __future__ import annotations

import socket
import struct
from pathlib import Path

import pytest

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.lobby_session import LobbyStatus
from models.room_connection_info import RoomConnectionInfo
from models.types import DuelStatus, RoomInfo, Seat
from protocol.client import CtosMessage, ProtocolClient, StocMessage
from protocol.session import ProtocolSession


_EXPECTED_CLIENT_VERSION = (41 & 0xFF) | ((0 & 0xFF) << 8) | ((11 & 0xFF) << 16) | ((0 & 0xFF) << 24)


class _ScriptedSocket:
    def __init__(self, inbound: bytes) -> None:
        self.inbound = inbound
        self.sent_packets: list[bytes] = []
        self.timeout: float | None = None

    def settimeout(self, timeout: float) -> None:
        self.timeout = timeout

    def sendall(self, data: bytes) -> None:
        self.sent_packets.append(data)

    def recv(self, size: int) -> bytes:
        chunk, self.inbound = self.inbound[:size], self.inbound[size:]
        return chunk

    def shutdown(self, how: int) -> None:
        del how

    def close(self) -> None:
        pass


class _StubBackend:
    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return ()

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del action
        return context

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def _frame(message_id: int, payload: bytes = b"") -> bytes:
    packet = bytes((message_id,)) + payload
    return struct.pack("<H", len(packet)) + packet


def _fixed_utf16le(value: str, code_units: int = 20) -> bytes:
    encoded = value.encode("utf-16le")[: code_units * 2 - 2]
    return encoded.ljust(code_units * 2, b"\0")


def test_successful_lobby_handshake_sends_exact_packets_and_hands_off_to_active_duel(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    deck_path = tmp_path / "test.ydk"
    deck_path.write_text("#main\n46986414\n#extra\n!side\n", encoding="utf-8")

    connection_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=7911,
        room_password="room-pass",
        protocol_version=0x1357,
        display_name="YugAI",
        deck_selection=str(deck_path),
    )
    # TypeChange encodes seat in the low nibble and host status in the high nibble.
    assigned_seat = 2
    type_change = bytes((0x10 | assigned_seat,))
    scripted_socket = _ScriptedSocket(
        _frame(StocMessage.TypeChange, type_change) + _frame(StocMessage.DuelStart)
    )
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: scripted_socket)

    duel_session = DuelSession(
        session_id="lobby-contract-001",
        room_info=RoomInfo(host=connection_info.host, port=connection_info.port),
        seat=Seat.PLAYER_1,
    )
    protocol_session = ProtocolSession(
        client=ProtocolClient(),
        engine=EngineBinding(backend=_StubBackend()),
        duel_session=duel_session,
    )

    protocol_session.connect(connection_info)  # type: ignore[arg-type]

    expected_join_payload = (
        struct.pack("<H", connection_info.protocol_version)
        + b"\x00\x00"
        + struct.pack("<i", 0)  # No separate room id is supplied by RoomConnectionInfo.
        + _fixed_utf16le(connection_info.room_password)
        + struct.pack("<I", _EXPECTED_CLIENT_VERSION)
    )
    expected_update_deck_payload = (
        struct.pack("<I", 1)
        + struct.pack("<I", 0)
        + struct.pack("<I", 46986414)
    )
    assert scripted_socket.sent_packets == [
        _frame(CtosMessage.PlayerInfo, _fixed_utf16le(connection_info.display_name)),
        _frame(CtosMessage.JoinGame, expected_join_payload),
        _frame(CtosMessage.UpdateDeck, expected_update_deck_payload),
        _frame(CtosMessage.HsReady),
    ]
    assert duel_session.lobby_session.seat == assigned_seat
    assert duel_session.lobby_session.is_host is True
    assert duel_session.lobby_session.lobby_status is LobbyStatus.AWAITING_START
    assert duel_session.status is DuelStatus.ACTIVE


def test_host_session_auto_sends_start_when_another_duelist_is_ready(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    deck_path = tmp_path / "test.ydk"
    deck_path.write_text("#main\n46986414\n#extra\n!side\n", encoding="utf-8")

    connection_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=7911,
        room_password="room-pass",
        protocol_version=0x1357,
        display_name="YugAI",
        deck_selection=str(deck_path),
    )
    type_change = bytes((0x10,))
    other_ready = bytes((0x19,))
    scripted_socket = _ScriptedSocket(
        _frame(StocMessage.TypeChange, type_change)
        + _frame(StocMessage.HsPlayerChange, other_ready)
        + _frame(StocMessage.DuelStart)
    )
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: scripted_socket)

    duel_session = DuelSession(
        session_id="lobby-contract-002",
        room_info=RoomInfo(host=connection_info.host, port=connection_info.port),
        seat=Seat.PLAYER_1,
    )
    protocol_session = ProtocolSession(
        client=ProtocolClient(),
        engine=EngineBinding(backend=_StubBackend()),
        duel_session=duel_session,
    )

    protocol_session.connect(connection_info)  # type: ignore[arg-type]

    expected_join_payload = (
        struct.pack("<H", connection_info.protocol_version)
        + b"\x00\x00"
        + struct.pack("<i", 0)
        + _fixed_utf16le(connection_info.room_password)
        + struct.pack("<I", _EXPECTED_CLIENT_VERSION)
    )
    expected_update_deck_payload = (
        struct.pack("<I", 1)
        + struct.pack("<I", 0)
        + struct.pack("<I", 46986414)
    )
    assert scripted_socket.sent_packets == [
        _frame(CtosMessage.PlayerInfo, _fixed_utf16le(connection_info.display_name)),
        _frame(CtosMessage.JoinGame, expected_join_payload),
        _frame(CtosMessage.UpdateDeck, expected_update_deck_payload),
        _frame(CtosMessage.HsReady),
        _frame(CtosMessage.HsStart),
    ]
    assert duel_session.lobby_session.is_host is True
    assert duel_session.status is DuelStatus.ACTIVE
