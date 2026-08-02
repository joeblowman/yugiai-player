from __future__ import annotations

import socket
import struct
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.lobby_session import LobbyStatus
from models.room_connection_info import RoomConnectionInfo
from models.types import DuelStatus, Seat
from protocol.client import CtosMessage, ProtocolClient, StocMessage
from protocol.session import ProtocolSession


@dataclass(slots=True)
class _RecordedRoomHost:
    listener: socket.socket
    ready_received: threading.Event = field(default_factory=threading.Event)
    permit_duel_start: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    received_messages: list[tuple[int, bytes]] = field(default_factory=list)
    errors: list[BaseException] = field(default_factory=list)
    _connection: socket.socket | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)

    @property
    def port(self) -> int:
        return int(self.listener.getsockname()[1])

    def start(self) -> None:
        self._thread = threading.Thread(target=self._serve, name="recorded-room-host", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self.permit_duel_start.set()
        if self._connection is not None:
            try:
                self._connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._connection.close()
        self.listener.close()
        if self._thread is not None:
            self._thread.join(timeout=2.0)

    def _serve(self) -> None:
        try:
            connection, _address = self.listener.accept()
            self._connection = connection
            connection.settimeout(2.0)

            player_info = self._receive_message(connection)
            self.received_messages.append(player_info)
            join_game = self._receive_message(connection)
            self.received_messages.append(join_game)

            # Low nibble is the assigned seat; bit 0x10 is the host flag.
            self._send_message(connection, StocMessage.TypeChange, b"\x01")

            update_deck = self._receive_message(connection)
            self.received_messages.append(update_deck)

            ready = self._receive_message(connection)
            self.received_messages.append(ready)
            self.ready_received.set()

            if not self.permit_duel_start.wait(timeout=2.0):
                raise TimeoutError("test did not permit the recorded host to start the duel")

            # Capture any duplicate ready already queued before the duel starts.
            connection.settimeout(0.05)
            try:
                duplicate = self._receive_message(connection)
            except TimeoutError:
                pass
            else:
                self.received_messages.append(duplicate)

            self._send_message(connection, StocMessage.DuelStart)
        except BaseException as error:
            self.errors.append(error)
            self.ready_received.set()
        finally:
            self.finished.set()

    @staticmethod
    def _receive_message(connection: socket.socket) -> tuple[int, bytes]:
        header = _RecordedRoomHost._receive_exact(connection, 2)
        packet_length = struct.unpack("<H", header)[0]
        if packet_length < 1:
            raise AssertionError("client sent a packet without a message id")
        packet = _RecordedRoomHost._receive_exact(connection, packet_length)
        return packet[0], packet[1:]

    @staticmethod
    def _receive_exact(connection: socket.socket, size: int) -> bytes:
        chunks: list[bytes] = []
        while size:
            try:
                chunk = connection.recv(size)
            except TimeoutError as error:
                raise TimeoutError("timed out waiting for a framed client message") from error
            if not chunk:
                raise ConnectionError("client disconnected during the lobby handshake")
            chunks.append(chunk)
            size -= len(chunk)
        return b"".join(chunks)

    @staticmethod
    def _send_message(
        connection: socket.socket, message: StocMessage, payload: bytes = b""
    ) -> None:
        packet = bytes((int(message),)) + payload
        connection.sendall(struct.pack("<H", len(packet)) + packet)


@pytest.fixture
def recorded_room_host() -> Iterator[_RecordedRoomHost]:
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(2.0)
    host = _RecordedRoomHost(listener)
    host.start()
    try:
        yield host
    finally:
        host.close()


class _NoopBackend:
    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return ()

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del action
        return context

    def fork_context(self, context: GameContext) -> GameContext:
        return context


def test_join_ready_and_duel_start_handoff(
    recorded_room_host: _RecordedRoomHost,
    tmp_path: Path,
) -> None:
    deck_path = tmp_path / "recorded.ydk"
    deck_path.write_text("#main\n46986414\n#extra\n!side\n", encoding="utf-8")

    connection_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=recorded_room_host.port,
        room_password="recorded-room",
        protocol_version=0x1361,
        display_name="Integration AI",
        deck_selection=str(deck_path),
    )
    duel_session = DuelSession(
        session_id="lobby-integration-001",
        room_info=connection_info,  # type: ignore[arg-type]
        seat=Seat.PLAYER_1,
    )
    protocol_session = ProtocolSession(
        client=ProtocolClient(timeout_seconds=2.0),
        engine=EngineBinding(backend=_NoopBackend()),
        duel_session=duel_session,
    )
    connect_errors: list[BaseException] = []

    def connect() -> None:
        try:
            protocol_session.connect()
        except BaseException as error:
            connect_errors.append(error)

    client_thread = threading.Thread(target=connect, name="lobby-client", daemon=True)
    client_thread.start()

    assert recorded_room_host.ready_received.wait(timeout=2.5), "lobby handshake timed out"
    assert not recorded_room_host.errors, recorded_room_host.errors
    assert [message_id for message_id, _payload in recorded_room_host.received_messages] == [
        CtosMessage.PlayerInfo,
        CtosMessage.JoinGame,
        CtosMessage.UpdateDeck,
        CtosMessage.HsReady,
    ]
    assert duel_session.lobby_session.seat == 1
    assert duel_session.lobby_session.is_host is False
    assert duel_session.lobby_session.lobby_status is LobbyStatus.AWAITING_START
    assert duel_session.status is DuelStatus.CONNECTING

    recorded_room_host.permit_duel_start.set()
    client_thread.join(timeout=2.5)

    assert not client_thread.is_alive(), "client did not return after DuelStart"
    assert not connect_errors, connect_errors
    assert recorded_room_host.finished.wait(timeout=0.5), "recorded host did not finish"
    assert not recorded_room_host.errors, recorded_room_host.errors
    assert (
        sum(
            message_id == CtosMessage.HsReady
            for message_id, _payload in recorded_room_host.received_messages
        )
        == 1
    )
    assert duel_session.status is DuelStatus.ACTIVE
