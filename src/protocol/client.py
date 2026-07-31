from __future__ import annotations

import socket
import struct
from dataclasses import dataclass
from enum import IntEnum

from models.types import RoomInfo


class CtosMessage(IntEnum):
    Response = 0x01
    UpdateDeck = 0x02
    HandResult = 0x03
    TpResult = 0x04
    PlayerInfo = 0x10
    CreateGame = 0x11
    JoinGame = 0x12
    LeaveGame = 0x13
    Surrender = 0x14
    TimeConfirm = 0x15
    Chat = 0x16
    HsToDuelist = 0x20
    HsToObserver = 0x21
    HsReady = 0x22
    HsNotReady = 0x23
    HsKick = 0x24
    HsStart = 0x25
    RematchResponse = 0xF0


class StocMessage(IntEnum):
    GameMsg = 0x01
    ErrorMsg = 0x02
    SelectHand = 0x03
    SelectTp = 0x04
    HandResult = 0x05
    TpResult = 0x06
    ChangeSide = 0x07
    WaitingSide = 0x08
    CreateGame = 0x11
    JoinGame = 0x12
    TypeChange = 0x13
    LeaveGame = 0x14
    DuelStart = 0x15
    DuelEnd = 0x16
    Replay = 0x17
    TimeLimit = 0x18
    Chat = 0x19
    HsPlayerEnter = 0x20
    HsPlayerChange = 0x21
    HsWatchChange = 0x22
    Rematch = 0xF1
    WaitingRematch = 0xF2


@dataclass(slots=True)
class ProtocolMessage:
    message_id: int
    payload: bytes

    @property
    def stoc_message(self) -> StocMessage | None:
        try:
            return StocMessage(self.message_id)
        except ValueError:
            return None


class ProtocolClientError(RuntimeError):
    pass


class ProtocolClient:
    def __init__(self, room_info: RoomInfo | None = None, timeout_seconds: float = 10.0) -> None:
        self.room_info = room_info
        self.timeout_seconds = timeout_seconds
        self._socket: socket.socket | None = None

    @property
    def is_connected(self) -> bool:
        return self._socket is not None

    def connect(self, room_info: RoomInfo | None = None) -> None:
        if room_info is not None:
            self.room_info = room_info
        if self.room_info is None:
            raise ProtocolClientError("room info is required to connect")
        if self._socket is not None:
            return
        self._socket = socket.create_connection(
            (self.room_info.host, self.room_info.port), timeout=self.timeout_seconds
        )
        self._socket.settimeout(self.timeout_seconds)

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        self.connect(room_info)

    def close(self) -> None:
        if self._socket is None:
            return
        try:
            self._socket.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        finally:
            self._socket.close()
            self._socket = None

    def send_message(self, message_id: int, payload: bytes = b"") -> None:
        if self._socket is None:
            raise ProtocolClientError("client is not connected")
        if not 0 <= message_id <= 0xFF:
            raise ProtocolClientError(f"message id out of range: {message_id}")
        packet = struct.pack("<B", message_id) + payload
        self._send_packet(packet)

    def send_ctos(self, message: CtosMessage, payload: bytes = b"") -> None:
        self.send_message(int(message), payload)

    def send_packet(self, packet: bytes) -> None:
        if self._socket is None:
            raise ProtocolClientError("client is not connected")
        self._send_packet(packet)

    def receive_packet(self) -> bytes:
        if self._socket is None:
            raise ProtocolClientError("client is not connected")
        header = self._recv_exact(2)
        packet_length = struct.unpack("<H", header)[0]
        if packet_length <= 0:
            raise ProtocolClientError("received an empty packet")
        return self._recv_exact(packet_length)

    def receive_message(self) -> ProtocolMessage:
        packet = self.receive_packet()
        if len(packet) < 1:
            raise ProtocolClientError("received a packet without a message id")
        return ProtocolMessage(message_id=packet[0], payload=packet[1:])

    def _send_packet(self, packet: bytes) -> None:
        if len(packet) > 0xFFFF:
            raise ProtocolClientError("packet too large")
        assert self._socket is not None
        self._socket.sendall(struct.pack("<H", len(packet)) + packet)

    def _recv_exact(self, size: int) -> bytes:
        assert self._socket is not None
        chunks: list[bytes] = []
        remaining = size
        while remaining > 0:
            chunk = self._socket.recv(remaining)
            if not chunk:
                raise ProtocolClientError("connection closed while reading packet")
            chunks.append(chunk)
            remaining -= len(chunk)
        return b"".join(chunks)

