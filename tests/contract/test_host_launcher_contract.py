from __future__ import annotations

import json
from pathlib import Path

import pytest

from cli.bot_loop import LobbyHandshakeOutcome
from models.types import DuelStatus
from cli.host_launcher import (
    HostLaunchError,
    launch_host_and_connect,
    launch_host_process,
    shutdown_self_host_runtime,
    wait_for_self_host_termination,
)
from models.room_connection_info import RoomConnectionInfo
from models.room_host_config import RoomHostConfig


class _FakeProcess:
    def __init__(
        self,
        *,
        stdout_lines: list[str],
        stderr_lines: list[str] | None = None,
        exit_code: int = 0,
        running: bool = True,
    ) -> None:
        self.stdout = iter(stdout_lines)
        self.stderr = iter(stderr_lines or [])
        self._exit_code = exit_code
        self.returncode: int | None = None if running else exit_code
        self.terminated = False
        self.killed = False
        self.wait_calls = 0

    def poll(self) -> int | None:
        return self.returncode

    def terminate(self) -> None:
        self.terminated = True
        self.returncode = self._exit_code

    def wait(self, timeout: float | None = None) -> int:
        del timeout
        self.wait_calls += 1
        if self.returncode is None:
            self.returncode = self._exit_code
        return self.returncode

    def kill(self) -> None:
        self.killed = True
        self.returncode = self._exit_code


def _write_fake_binary(tmp_path: Path) -> Path:
    binary_path = tmp_path / "ygopro"
    binary_path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    binary_path.chmod(0o755)
    return binary_path


def test_launch_host_process_spawns_headless_host_with_contract_arguments(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    popen_calls: list[dict[str, object]] = []
    room_started = json.dumps(
        {"event": "ROOM_STARTED", "timestamp": "2026-08-01T12:00:00Z", "detail": {"port": 7911}}
    )

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        popen_calls.append({"args": args, "kwargs": kwargs})
        return _FakeProcess(stdout_lines=[f"{room_started}\n"])

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)

    result = launch_host_process(
        RoomHostConfig(
            host="127.0.0.1",
            port=7911,
            room_name="[AI] Room",
            room_password="secret",
            protocol_version=13,
            mode="match",
            best_of=3,
            config_file="config/headless-room.json",
        )
    )

    assert result == 0
    assert len(popen_calls) == 1

    command = popen_calls[0]["args"][0]
    kwargs = popen_calls[0]["kwargs"]
    assert command == [
        str(host_binary),
        "--host-headless",
        "Name=[AI] Room",
        "Port=7911",
        "Mode=match",
        "BestOf=3",
        "Password=secret",
        "ConfigFile=config/headless-room.json",
    ]
    assert kwargs["cwd"] == str(host_binary.parent)
    assert kwargs["stdin"] is not None
    assert kwargs["stdout"] is not None
    assert kwargs["stderr"] is not None
    assert kwargs["text"] is True


def test_launch_host_process_fails_on_error_lifecycle_event(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    error_event = json.dumps(
        {
            "event": "ERROR",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"reason": "port 7911 already in use"},
        }
    )

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        return _FakeProcess(stdout_lines=[f"{error_event}\n"], exit_code=2)

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)

    with pytest.raises(HostLaunchError, match="reported ERROR event before ROOM_STARTED") as error:
        launch_host_process(
            RoomHostConfig(
                host="127.0.0.1",
                port=7911,
                room_name="[AI] Room",
                room_password="",
                protocol_version=13,
            )
        )

    assert "port 7911 already in use" in str(error.value)


def test_launch_host_process_reports_clear_failure_on_early_subprocess_exit(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        return _FakeProcess(
            stdout_lines=[],
            stderr_lines=["bind failed"],
            exit_code=1,
            running=False,
        )

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)

    with pytest.raises(HostLaunchError, match="exited unexpectedly before ROOM_STARTED") as error:
        launch_host_process(
            RoomHostConfig(
                host="127.0.0.1",
                port=7911,
                room_name="[AI] Room",
                room_password="",
                protocol_version=13,
            )
        )

    assert "bind failed" in str(error.value)


def test_launch_host_process_reports_clear_failure_when_subprocess_cannot_start(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        raise OSError("permission denied")

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)

    with pytest.raises(HostLaunchError, match="failed to start headless host process") as error:
        launch_host_process(
            RoomHostConfig(
                host="127.0.0.1",
                port=7911,
                room_name="[AI] Room",
                room_password="",
                protocol_version=13,
            )
        )

    rendered = str(error.value)
    assert "permission denied" in rendered
    assert "command=" in rendered


def test_launch_host_and_connect_reports_unexpected_exit_after_room_started(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    room_started = json.dumps(
        {
            "event": "ROOM_STARTED",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"port": 7911},
        }
    )

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        return _FakeProcess(
            stdout_lines=[f"{room_started}\n"],
            stderr_lines=["socket closed unexpectedly"],
            exit_code=3,
            running=False,
        )

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)

    with pytest.raises(HostLaunchError, match="exited unexpectedly after ROOM_STARTED") as error:
        launch_host_and_connect(
            RoomHostConfig(
                host="127.0.0.1",
                port=7911,
                room_name="[AI] Room",
                room_password="secret",
                protocol_version=13,
            ),
            connection_info=RoomConnectionInfo(
                host="127.0.0.1",
                port=7911,
                room_password="secret",
                protocol_version=13,
                display_name="YugiAI",
                deck_selection="decks/test.ydk",
            ),
        )

    assert "exit code 3" in str(error.value)


def test_launch_host_and_connect_uses_existing_handshake_after_room_started(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    room_started = json.dumps(
        {
            "event": "ROOM_STARTED",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"port": 7911},
        }
    )

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        return _FakeProcess(stdout_lines=[f"{room_started}\n"])

    handshake_inputs: list[object] = []

    def fake_handshake(connection_info: object, **kwargs: object) -> LobbyHandshakeOutcome:
        del kwargs
        handshake_inputs.append(connection_info)
        session = type("_Session", (), {"disconnect": lambda self: None})()
        return LobbyHandshakeOutcome(session=session, failure_reason=None)

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)
    monkeypatch.setattr("cli.host_launcher.initiate_lobby_handshake", fake_handshake)

    outcome = launch_host_and_connect(
        RoomHostConfig(
            host="127.0.0.1",
            port=7911,
            room_name="[AI] Room",
            room_password="secret",
            protocol_version=13,
        ),
        connection_info=RoomConnectionInfo(
            host="127.0.0.1",
            port=7911,
            room_password="secret",
            protocol_version=13,
            display_name="YugiAI",
            deck_selection="decks/test.ydk",
        ),
    )

    assert len(handshake_inputs) == 1
    launched_connection = handshake_inputs[0]
    assert getattr(launched_connection, "host") == "127.0.0.1"
    assert getattr(launched_connection, "port") == 7911
    assert getattr(launched_connection, "room_password") == "secret"

    shutdown_self_host_runtime(outcome.session)


def test_wait_for_self_host_termination_returns_when_room_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    room_started = json.dumps(
        {
            "event": "ROOM_STARTED",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"port": 7911},
        }
    )
    room_closed = json.dumps(
        {
            "event": "ROOM_CLOSED",
            "timestamp": "2026-08-01T12:00:09Z",
            "detail": {"reason": "duel_ended"},
        }
    )

    created_processes: list[_FakeProcess] = []

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        process = _FakeProcess(stdout_lines=[f"{room_started}\n", f"{room_closed}\n"])
        created_processes.append(process)
        return process

    class _FakeSession:
        def __init__(self) -> None:
            self.duel_session = type("_DuelSession", (), {"status": DuelStatus.ACTIVE})()

        def disconnect(self) -> None:
            pass

    def fake_handshake(connection_info: object, **kwargs: object) -> LobbyHandshakeOutcome:
        del connection_info, kwargs
        return LobbyHandshakeOutcome(session=_FakeSession(), failure_reason=None)

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)
    monkeypatch.setattr("cli.host_launcher.initiate_lobby_handshake", fake_handshake)

    outcome = launch_host_and_connect(
        RoomHostConfig(
            host="127.0.0.1",
            port=7911,
            room_name="[AI] Room",
            room_password="secret",
            protocol_version=13,
        ),
        connection_info=RoomConnectionInfo(
            host="127.0.0.1",
            port=7911,
            room_password="secret",
            protocol_version=13,
            display_name="YugiAI",
            deck_selection="decks/test.ydk",
        ),
    )

    reason = wait_for_self_host_termination(outcome.session, poll_interval_seconds=0.01)
    assert reason == "room closed (duel_ended)"
    assert len(created_processes) == 1
    assert created_processes[0].terminated is True
    assert created_processes[0].wait_calls >= 1
    shutdown_self_host_runtime(outcome.session)


def test_wait_for_self_host_termination_returns_when_duel_session_ends(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    room_started = json.dumps(
        {
            "event": "ROOM_STARTED",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"port": 7911},
        }
    )

    created_processes: list[_FakeProcess] = []

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        process = _FakeProcess(stdout_lines=[f"{room_started}\n"])
        created_processes.append(process)
        return process

    class _FakeSession:
        def __init__(self) -> None:
            self.duel_session = type("_DuelSession", (), {"status": DuelStatus.ENDED_WIN})()

        def disconnect(self) -> None:
            pass

    def fake_handshake(connection_info: object, **kwargs: object) -> LobbyHandshakeOutcome:
        del connection_info, kwargs
        return LobbyHandshakeOutcome(session=_FakeSession(), failure_reason=None)

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)
    monkeypatch.setattr("cli.host_launcher.initiate_lobby_handshake", fake_handshake)

    outcome = launch_host_and_connect(
        RoomHostConfig(
            host="127.0.0.1",
            port=7911,
            room_name="[AI] Room",
            room_password="secret",
            protocol_version=13,
        ),
        connection_info=RoomConnectionInfo(
            host="127.0.0.1",
            port=7911,
            room_password="secret",
            protocol_version=13,
            display_name="YugiAI",
            deck_selection="decks/test.ydk",
        ),
    )

    reason = wait_for_self_host_termination(outcome.session, poll_interval_seconds=0.01)
    assert reason == "duel session ended with status ENDED_WIN"
    assert len(created_processes) == 1
    assert created_processes[0].terminated is True
    assert created_processes[0].wait_calls >= 1
    shutdown_self_host_runtime(outcome.session)


def test_launch_host_and_connect_terminates_host_on_join_failure(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    room_started = json.dumps(
        {
            "event": "ROOM_STARTED",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"port": 7911},
        }
    )
    created_processes: list[_FakeProcess] = []

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        process = _FakeProcess(stdout_lines=[f"{room_started}\n"])
        created_processes.append(process)
        return process

    def fake_handshake(connection_info: object, **kwargs: object) -> LobbyHandshakeOutcome:
        del connection_info, kwargs
        return LobbyHandshakeOutcome(session=None, failure_reason="join refused")

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)
    monkeypatch.setattr("cli.host_launcher.initiate_lobby_handshake", fake_handshake)

    with pytest.raises(HostLaunchError, match="joining self-hosted room"):
        launch_host_and_connect(
            RoomHostConfig(
                host="127.0.0.1",
                port=7911,
                room_name="[AI] Room",
                room_password="secret",
                protocol_version=13,
            ),
            connection_info=RoomConnectionInfo(
                host="127.0.0.1",
                port=7911,
                room_password="secret",
                protocol_version=13,
                display_name="YugiAI",
                deck_selection="decks/test.ydk",
            ),
        )

    assert len(created_processes) == 1
    assert created_processes[0].terminated is True
    assert created_processes[0].wait_calls >= 1


def test_wait_for_self_host_termination_terminates_host_on_unexpected_disconnect(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    host_binary = _write_fake_binary(tmp_path)
    monkeypatch.setenv("YUGIAI_EDOPRO_BINARY", str(host_binary))

    room_started = json.dumps(
        {
            "event": "ROOM_STARTED",
            "timestamp": "2026-08-01T12:00:00Z",
            "detail": {"port": 7911},
        }
    )
    created_processes: list[_FakeProcess] = []

    def fake_popen(*args: object, **kwargs: object) -> _FakeProcess:
        del args, kwargs
        process = _FakeProcess(stdout_lines=[f"{room_started}\n"])
        created_processes.append(process)
        return process

    class _FakeSession:
        def __init__(self) -> None:
            self.duel_session = type("_DuelSession", (), {"status": DuelStatus.ACTIVE})()

        def disconnect(self) -> None:
            pass

    def fake_handshake(connection_info: object, **kwargs: object) -> LobbyHandshakeOutcome:
        del connection_info, kwargs
        return LobbyHandshakeOutcome(session=_FakeSession(), failure_reason=None)

    monkeypatch.setattr("cli.host_launcher.subprocess.Popen", fake_popen)
    monkeypatch.setattr("cli.host_launcher.initiate_lobby_handshake", fake_handshake)

    outcome = launch_host_and_connect(
        RoomHostConfig(
            host="127.0.0.1",
            port=7911,
            room_name="[AI] Room",
            room_password="secret",
            protocol_version=13,
        ),
        connection_info=RoomConnectionInfo(
            host="127.0.0.1",
            port=7911,
            room_password="secret",
            protocol_version=13,
            display_name="YugiAI",
            deck_selection="decks/test.ydk",
        ),
    )

    with pytest.raises(HostLaunchError, match="lifecycle stream ended before ROOM_CLOSED"):
        wait_for_self_host_termination(outcome.session, poll_interval_seconds=0.01)

    assert len(created_processes) == 1
    assert created_processes[0].terminated is True
    assert created_processes[0].wait_calls >= 1
    shutdown_self_host_runtime(outcome.session)