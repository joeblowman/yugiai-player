from __future__ import annotations

import socket
import struct
from dataclasses import dataclass
from enum import IntEnum
from typing import Iterable

from models.room_connection_info import RoomConnectionInfo
from models.types import RoomInfo

_FIXED_STRING_CODE_UNITS = 20
_JOIN_GAME_PADDING = b"\x00\x00"
_DEFAULT_CLIENT_VERSION = (41 & 0xFF) | ((0 & 0xFF) << 8) | ((11 & 0xFF) << 16) | ((0 & 0xFF) << 24)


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


class PlayerChange(IntEnum):
    Observe = 0x08
    Ready = 0x09
    NotReady = 0x0A
    Leave = 0x0B


@dataclass(frozen=True, slots=True)
class TypeChangeInfo:
    seat: int
    is_host: bool

    @classmethod
    def from_payload(cls, payload: bytes) -> TypeChangeInfo:
        value = _single_byte_payload(StocMessage.TypeChange, payload)
        return cls(seat=value & 0x0F, is_host=bool((value >> 4) & 0x0F))


@dataclass(frozen=True, slots=True)
class HsPlayerChangeInfo:
    seat: int
    state: int

    @classmethod
    def from_payload(cls, payload: bytes) -> HsPlayerChangeInfo:
        value = _single_byte_payload(StocMessage.HsPlayerChange, payload)
        return cls(seat=(value >> 4) & 0x0F, state=value & 0x0F)

    @property
    def destination_seat(self) -> int | None:
        return self.state if self.state < int(PlayerChange.Observe) else None

    @property
    def player_change(self) -> PlayerChange | None:
        try:
            return PlayerChange(self.state)
        except ValueError:
            return None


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

    @property
    def type_change(self) -> TypeChangeInfo | None:
        if self.stoc_message is not StocMessage.TypeChange:
            return None
        return TypeChangeInfo.from_payload(self.payload)

    @property
    def hs_player_change(self) -> HsPlayerChangeInfo | None:
        if self.stoc_message is not StocMessage.HsPlayerChange:
            return None
        return HsPlayerChangeInfo.from_payload(self.payload)


class ProtocolClientError(RuntimeError):
    pass


class ProtocolClient:
    def __init__(
        self,
        room_info: RoomInfo | RoomConnectionInfo | None = None,
        timeout_seconds: float = 10.0,
    ) -> None:
        self.room_info = room_info
        self.timeout_seconds = timeout_seconds
        self._socket: socket.socket | None = None

    @property
    def is_connected(self) -> bool:
        return self._socket is not None

    def connect(self, room_info: RoomInfo | RoomConnectionInfo | None = None) -> None:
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

    def join_room(self, room_info: RoomInfo | RoomConnectionInfo | None = None) -> None:
        self.connect(room_info)
        if isinstance(self.room_info, RoomConnectionInfo):
            self.send_player_info(self.room_info.display_name)
            self.send_join_game(
                protocol_version=self.room_info.protocol_version,
                room_password=self.room_info.room_password,
            )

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

    def send_player_info(self, display_name: str) -> None:
        self.send_ctos(CtosMessage.PlayerInfo, _encode_fixed_utf16le(display_name))

    def send_join_game(
        self,
        *,
        protocol_version: int,
        room_password: str,
        room_id: int = 0,
    ) -> None:
        wire_version, client_version = _coerce_join_versions(protocol_version)
        try:
            payload = (
                struct.pack("<H", wire_version)
                + _JOIN_GAME_PADDING
                + struct.pack("<i", room_id)
                + _encode_fixed_utf16le(room_password)
                + struct.pack("<I", client_version)
            )
        except (OverflowError, struct.error) as error:
            raise ProtocolClientError("JoinGame numeric value is out of range") from error
        self.send_ctos(CtosMessage.JoinGame, payload)

    def send_hs_ready(self) -> None:
        self.send_ctos(CtosMessage.HsReady)

    def send_hs_start(self) -> None:
        self.send_ctos(CtosMessage.HsStart)

    def send_update_deck(self, main_and_extra_codes: Iterable[int], side_codes: Iterable[int]) -> None:
        try:
            main_and_extra = [int(code) for code in main_and_extra_codes]
            side = [int(code) for code in side_codes]
        except (TypeError, ValueError) as error:
            raise ProtocolClientError("deck codes must be integers") from error

        payload = struct.pack("<I", len(main_and_extra)) + struct.pack("<I", len(side))
        for code in main_and_extra:
            if not 0 <= code <= 0xFFFFFFFF:
                raise ProtocolClientError("deck code is out of range")
            payload += struct.pack("<I", code)
        for code in side:
            if not 0 <= code <= 0xFFFFFFFF:
                raise ProtocolClientError("deck code is out of range")
            payload += struct.pack("<I", code)

        self.send_ctos(CtosMessage.UpdateDeck, payload)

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


def _encode_fixed_utf16le(value: str, code_units: int = _FIXED_STRING_CODE_UNITS) -> bytes:
    if not isinstance(value, str):
        raise ProtocolClientError("fixed-length text value must be a string")
    encoded = value.encode("utf-16le")
    encoded = encoded[: code_units * 2 - 2]
    return encoded.ljust(code_units * 2, b"\0")


def _single_byte_payload(message: StocMessage, payload: bytes) -> int:
    if len(payload) != 1:
        raise ProtocolClientError(
            f"{message.name} payload must contain exactly one byte; got {len(payload)}"
        )
    return payload[0]


def _coerce_join_versions(protocol_version: int) -> tuple[int, int]:
    if protocol_version < 0:
        raise ProtocolClientError("JoinGame protocol_version must be non-negative")

    # Legacy launchers often pass only the low 16-bit room protocol value.
    # In that case, use a known-compatible packed client version.
    if protocol_version <= 0xFFFF:
        return protocol_version, _DEFAULT_CLIENT_VERSION
    return protocol_version & 0xFFFF, protocol_version & 0xFFFFFFFF
