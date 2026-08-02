from __future__ import annotations

import socket
import struct

import pytest

from models.room_connection_info import RoomConnectionInfo
from protocol.client import (
    CtosMessage,
    PlayerChange,
    ProtocolClient,
    ProtocolClientError,
    ProtocolMessage,
    StocMessage,
)


_EXPECTED_CLIENT_VERSION = (41 & 0xFF) | ((0 & 0xFF) << 8) | ((11 & 0xFF) << 16) | ((0 & 0xFF) << 24)


class _RecordingSocket:
    def __init__(self) -> None:
        self.sent_packets: list[bytes] = []

    def settimeout(self, timeout: float) -> None:
        del timeout

    def sendall(self, data: bytes) -> None:
        self.sent_packets.append(data)


def _frame(message: CtosMessage, payload: bytes = b"") -> bytes:
    packet = bytes((message,)) + payload
    return struct.pack("<H", len(packet)) + packet


def _fixed_utf16le(value: str) -> bytes:
    return value.encode("utf-16le")[:38].ljust(40, b"\0")


def test_join_room_sends_windbot_player_info_then_join_game(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=7911,
        room_password="secret",
        protocol_version=0x1361,
        display_name="YugAI",
        deck_selection="deck.ydk",
    )
    recording_socket = _RecordingSocket()
    monkeypatch.setattr(socket, "create_connection", lambda *_args, **_kwargs: recording_socket)

    ProtocolClient().join_room(connection_info)

    join_payload = (
        struct.pack("<H", connection_info.protocol_version)
        + b"\x00\x00"
        + struct.pack("<i", 0)
        + _fixed_utf16le(connection_info.room_password)
        + struct.pack("<I", _EXPECTED_CLIENT_VERSION)
    )
    assert recording_socket.sent_packets == [
        _frame(CtosMessage.PlayerInfo, _fixed_utf16le(connection_info.display_name)),
        _frame(CtosMessage.JoinGame, join_payload),
    ]


def test_send_hs_ready_uses_empty_payload() -> None:
    client = ProtocolClient()
    recording_socket = _RecordingSocket()
    client._socket = recording_socket  # type: ignore[assignment]

    client.send_hs_ready()

    assert recording_socket.sent_packets == [_frame(CtosMessage.HsReady)]


def test_send_hs_start_uses_empty_payload() -> None:
    client = ProtocolClient()
    recording_socket = _RecordingSocket()
    client._socket = recording_socket  # type: ignore[assignment]

    client.send_hs_start()

    assert recording_socket.sent_packets == [_frame(CtosMessage.HsStart)]


def test_type_change_representation_decodes_seat_and_host_flag() -> None:
    message = ProtocolMessage(StocMessage.TypeChange, b"\x12")

    assert message.type_change is not None
    assert message.type_change.seat == 2
    assert message.type_change.is_host is True
    assert message.hs_player_change is None


@pytest.mark.parametrize(
    ("payload", "seat", "state", "destination", "change"),
    [
        (b"\x23", 2, 3, 3, None),
        (b"\x49", 4, 9, None, PlayerChange.Ready),
        (b"\x5b", 5, 11, None, PlayerChange.Leave),
    ],
)
def test_hs_player_change_representation(
    payload: bytes,
    seat: int,
    state: int,
    destination: int | None,
    change: PlayerChange | None,
) -> None:
    parsed = ProtocolMessage(StocMessage.HsPlayerChange, payload).hs_player_change

    assert parsed is not None
    assert parsed.seat == seat
    assert parsed.state == state
    assert parsed.destination_seat == destination
    assert parsed.player_change is change


def test_lobby_message_rejects_malformed_payload() -> None:
    message = ProtocolMessage(StocMessage.TypeChange, b"")

    with pytest.raises(ProtocolClientError, match="exactly one byte"):
        _ = message.type_change
