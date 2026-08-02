from __future__ import annotations

import io
import json
import socket
import struct
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from cli import host_launcher
from cli.bot_loop import initiate_lobby_handshake
from models.room_connection_info import RoomConnectionInfo
from models.room_host_config import RoomHostConfig
from models.types import DuelStatus
from protocol.client import CtosMessage, StocMessage


@dataclass(slots=True)
class _RecordedRoomHost:
    listener: socket.socket
    ready_received: threading.Event = field(default_factory=threading.Event)
    finished: threading.Event = field(default_factory=threading.Event)
    received_messages: list[tuple[int, bytes]] = field(default_factory=list)
    errors: list[BaseException] = field(default_factory=list)
    _connection: socket.socket | None = field(default=None, init=False, repr=False)
    _thread: threading.Thread | None = field(default=None, init=False, repr=False)

    @property
    def port(self) -> int:
        return int(self.listener.getsockname()[1])

    def start(self) -> None:
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def close(self) -> None:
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

            # Seat assignment: low nibble is seat, host flag unset.
            self._send_message(connection, StocMessage.TypeChange, b"\x01")

            update_deck = self._receive_message(connection)
            self.received_messages.append(update_deck)

            ready = self._receive_message(connection)
            self.received_messages.append(ready)
            self.ready_received.set()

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
            chunk = connection.recv(size)
            if not chunk:
                raise ConnectionError("client disconnected during lobby handshake")
            chunks.append(chunk)
            size -= len(chunk)
        return b"".join(chunks)

    @staticmethod
    def _send_message(connection: socket.socket, message: StocMessage, payload: bytes = b"") -> None:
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


class _FakeHostProcess:
    def __init__(self, lifecycle_lines: list[str]) -> None:
        self.stdout = io.StringIO("".join(lifecycle_lines))
        self.stderr = io.StringIO("")
        self.returncode: int | None = None

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.returncode = -15

    def kill(self) -> None:
        self.returncode = -9

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        if self.returncode is None:
            self.returncode = 0
        return self.returncode


def test_self_host_room_start_then_join_flow(
    monkeypatch: pytest.MonkeyPatch,
    recorded_room_host: _RecordedRoomHost,
    tmp_path: Path,
) -> None:
    deck_path = tmp_path / "integration.ydk"
    deck_path.write_text("#main\n46986414\n#extra\n!side\n", encoding="utf-8")

    launched_commands: list[list[str]] = []

    lifecycle_event = {
        "event": "ROOM_STARTED",
        "detail": {
            "host": "127.0.0.1",
            "port": recorded_room_host.port,
            "room": "Self Host Integration",
        },
    }

    def fake_popen(*args: object, **kwargs: object) -> _FakeHostProcess:
        del kwargs
        command = args[0]
        assert isinstance(command, list)
        launched_commands.append(command)
        return _FakeHostProcess([json.dumps(lifecycle_event) + "\n"])

    monkeypatch.setattr(host_launcher, "_resolve_host_binary", lambda: Path("/tmp/ygopro"))
    monkeypatch.setattr(host_launcher.subprocess, "Popen", fake_popen)

    host_config = RoomHostConfig(
        host="127.0.0.1",
        port=recorded_room_host.port,
        room_name="Self Host Integration",
        room_password="integration-pass",
        protocol_version=0x1361,
        mode="rush",
        best_of=5,
        config_file="config/self-host.json",
    )

    host_exit_code = host_launcher.launch_host_process(host_config)
    assert host_exit_code == 0
    assert launched_commands == [
        [
            "/tmp/ygopro",
            "--host-headless",
            "Name=Self Host Integration",
            f"Port={recorded_room_host.port}",
            "Mode=rush",
            "BestOf=5",
            "Password=integration-pass",
            "ConfigFile=config/self-host.json",
        ]
    ]

    connection_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=recorded_room_host.port,
        room_password="integration-pass",
        protocol_version=0x1361,
        display_name="Integration AI",
        deck_selection=str(deck_path),
    )
    outcome = initiate_lobby_handshake(connection_info, timeout_seconds=2.0)

    assert outcome.succeeded
    assert recorded_room_host.ready_received.wait(timeout=2.0)
    assert [message_id for message_id, _payload in recorded_room_host.received_messages] == [
        CtosMessage.PlayerInfo,
        CtosMessage.JoinGame,
        CtosMessage.UpdateDeck,
        CtosMessage.HsReady,
    ]
    assert outcome.session.duel_session.status is DuelStatus.ACTIVE
    assert not recorded_room_host.errors

    outcome.session.disconnect()
    host_launcher.shutdown_self_host_runtime(outcome.session)


def test_launch_host_and_connect_matches_external_join_ready_sequence(
    monkeypatch: pytest.MonkeyPatch,
    recorded_room_host: _RecordedRoomHost,
    tmp_path: Path,
) -> None:
    deck_path = tmp_path / "integration.ydk"
    deck_path.write_text("#main\n46986414\n#extra\n!side\n", encoding="utf-8")

    lifecycle_event = {
        "event": "ROOM_STARTED",
        "detail": {
            "host": "127.0.0.1",
            "port": recorded_room_host.port,
            "room": "Self Host Integration",
        },
    }

    def fake_popen(*args: object, **kwargs: object) -> _FakeHostProcess:
        del args, kwargs
        return _FakeHostProcess([json.dumps(lifecycle_event) + "\n"])

    monkeypatch.setattr(host_launcher, "_resolve_host_binary", lambda: Path("/tmp/ygopro"))
    monkeypatch.setattr(host_launcher.subprocess, "Popen", fake_popen)

    host_config = RoomHostConfig(
        host="127.0.0.1",
        port=recorded_room_host.port,
        room_name="Self Host Integration",
        room_password="integration-pass",
        protocol_version=0x1361,
    )
    connection_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=recorded_room_host.port,
        room_password="integration-pass",
        protocol_version=0x1361,
        display_name="Integration AI",
        deck_selection=str(deck_path),
    )

    outcome = host_launcher.launch_host_and_connect(
        host_config,
        connection_info,
        timeout_seconds=2.0,
    )

    assert outcome.succeeded
    assert recorded_room_host.ready_received.wait(timeout=2.0)
    assert [message_id for message_id, _payload in recorded_room_host.received_messages] == [
        CtosMessage.PlayerInfo,
        CtosMessage.JoinGame,
        CtosMessage.UpdateDeck,
        CtosMessage.HsReady,
    ]
    assert outcome.session.duel_session.status is DuelStatus.ACTIVE
    assert not recorded_room_host.errors

    outcome.session.disconnect()
    host_launcher.shutdown_self_host_runtime(outcome.session)