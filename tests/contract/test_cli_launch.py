from __future__ import annotations

import importlib
import signal
import socket
from collections.abc import Sequence
from time import monotonic

import pytest

from models.room_connection_info import RoomConnectionInfo

cli_main = importlib.import_module("cli.main")

_VALID_ARGS = (
    "Host=192.0.2.25",
    "Port=7911",
    "HostInfo=lan-room-password",
    "Version=4961",
    "name=YugiAI",
    "DeckFile=decks/contract-test.ydk",
)
_EXPECTED_CONNECTION_INFO = RoomConnectionInfo(
    host="192.0.2.25",
    port=7911,
    room_password="lan-room-password",
    protocol_version=4961,
    display_name="YugiAI",
    deck_selection="decks/contract-test.ydk",
)


def _invoke_cli(argv: Sequence[str]) -> int:
    try:
        return cli_main.main(argv)
    except SystemExit as error:
        return error.code if isinstance(error.code, int) else 1


def test_full_windbot_arguments_construct_connection_info_and_start_handshake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    constructed: list[RoomConnectionInfo] = []
    handshake_inputs: list[RoomConnectionInfo] = []

    def capture_connection_info(*args: object, **kwargs: object) -> RoomConnectionInfo:
        connection_info = RoomConnectionInfo(*args, **kwargs)  # type: ignore[arg-type]
        constructed.append(connection_info)
        return connection_info

    def record_connection_info(values: tuple[object, ...] | list[object]) -> None:
        handshake_inputs.extend(value for value in values if isinstance(value, RoomConnectionInfo))

    class FakeProtocolClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            record_connection_info((*args, *kwargs.values()))

    class FakeProtocolSession:
        def __init__(self, *args: object, **kwargs: object) -> None:
            record_connection_info((*args, *kwargs.values()))

        def connect(self, connection_info: object | None = None) -> None:
            record_connection_info([connection_info])

        def disconnect(self) -> None:
            pass

    monkeypatch.setattr(cli_main, "RoomConnectionInfo", capture_connection_info, raising=False)
    monkeypatch.setattr(cli_main, "ProtocolClient", FakeProtocolClient)
    monkeypatch.setattr(cli_main, "ProtocolSession", FakeProtocolSession)
    monkeypatch.setattr(signal, "pause", lambda: None)

    exit_code = _invoke_cli(_VALID_ARGS)

    assert exit_code == 0
    assert constructed == [_EXPECTED_CONNECTION_INFO]
    assert _EXPECTED_CONNECTION_INFO in handshake_inputs


def test_missing_host_exits_descriptively_before_connecting(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    connection_attempted = False

    class UnexpectedProtocolClient:
        def __init__(self, *args: object, **kwargs: object) -> None:
            del args, kwargs
            nonlocal connection_attempted
            connection_attempted = True

    monkeypatch.delenv("YUGIAI_ROOM_HOST", raising=False)
    monkeypatch.setattr(cli_main, "ProtocolClient", UnexpectedProtocolClient)

    exit_code = _invoke_cli(_VALID_ARGS[1:])
    error_output = capsys.readouterr().err.lower()

    assert exit_code != 0
    assert connection_attempted is False
    assert "host" in error_output
    assert "required" in error_output or "missing" in error_output


def test_unreachable_endpoint_reports_aborted_without_hanging(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    attempted_addresses: list[tuple[str, int]] = []

    def refuse_connection(
        address: tuple[str, int],
        timeout: float | None = None,
        source_address: tuple[str, int] | None = None,
        *,
        all_errors: bool = False,
    ) -> socket.socket:
        del timeout, source_address, all_errors
        attempted_addresses.append(address)
        raise ConnectionRefusedError("contract endpoint refused the connection")

    def unexpected_pause() -> None:
        pytest.fail("CLI blocked after the connection attempt")

    monkeypatch.setattr(socket, "create_connection", refuse_connection)
    monkeypatch.setattr(signal, "pause", unexpected_pause)

    started_at = monotonic()
    exit_code = _invoke_cli(_VALID_ARGS)
    elapsed = monotonic() - started_at
    output = " ".join(capsys.readouterr()).lower()

    assert attempted_addresses == [("192.0.2.25", 7911)]
    assert elapsed < 1.0
    assert exit_code != 0
    assert "aborted" in output
    assert "refused" in output or "unreachable" in output


def test_host_self_routes_to_host_launcher_instead_of_connect_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    launched_configs: list[object] = []
    launched_connections: list[object] = []

    class _FakeOutcome:
        def __init__(self) -> None:
            self.session = type("_Session", (), {"disconnect": lambda self: None})()

    def fake_launch_host_and_connect(config: object, connection_info: object, **kwargs: object) -> _FakeOutcome:
        launched_configs.append(config)
        launched_connections.append(connection_info)
        del kwargs
        return _FakeOutcome()

    def fake_wait_for_self_host_termination(session: object, **kwargs: object) -> str:
        del session, kwargs
        return "room closed (duel_ended)"

    def fake_shutdown_self_host_runtime(session: object) -> None:
        del session

    def unexpected_connect_path(*args: object, **kwargs: object) -> object:
        del args, kwargs
        pytest.fail("Host=self should bypass the connect-only handshake path")

    monkeypatch.setattr(cli_main.host_launcher, "launch_host_and_connect", fake_launch_host_and_connect)
    monkeypatch.setattr(
        cli_main.host_launcher,
        "wait_for_self_host_termination",
        fake_wait_for_self_host_termination,
    )
    monkeypatch.setattr(
        cli_main.host_launcher,
        "shutdown_self_host_runtime",
        fake_shutdown_self_host_runtime,
    )
    monkeypatch.setattr(cli_main, "initiate_lobby_handshake", unexpected_connect_path)
    monkeypatch.setattr(signal, "pause", lambda: None)

    exit_code = _invoke_cli(
        (
            "Host=self",
            "Port=7911",
            "Name=Self Hosted Room",
            "Mode=single",
            "Version=4961",
            "name=YugiAI",
            "DeckFile=decks/contract-test.ydk",
        )
    )

    assert exit_code == 0
    assert len(launched_configs) == 1
    launched_config = launched_configs[0]
    assert getattr(launched_config, "host") == "127.0.0.1"
    assert getattr(launched_config, "port") == 7911
    assert getattr(launched_config, "room_name") == "Self Hosted Room"
    assert getattr(launched_config, "protocol_version") == 4961
    assert getattr(launched_config, "mode") == "single"
    assert len(launched_connections) == 1
    launched_connection = launched_connections[0]
    assert getattr(launched_connection, "host") == "127.0.0.1"
    assert getattr(launched_connection, "port") == 7911
    assert getattr(launched_connection, "room_password") == ""
    assert getattr(launched_connection, "display_name") == "YugiAI"


def test_host_self_interruption_still_disconnects_and_shuts_down_runtime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    disconnect_calls: list[str] = []
    shutdown_calls: list[object] = []

    class _FakeSession:
        def disconnect(self) -> None:
            disconnect_calls.append("disconnect")

    class _FakeOutcome:
        def __init__(self) -> None:
            self.session = _FakeSession()

    def fake_launch_host_and_connect(config: object, connection_info: object, **kwargs: object) -> _FakeOutcome:
        del config, connection_info, kwargs
        return _FakeOutcome()

    def fake_wait_for_self_host_termination(session: object, **kwargs: object) -> str:
        del session, kwargs
        raise KeyboardInterrupt

    def fake_shutdown_self_host_runtime(session: object) -> None:
        shutdown_calls.append(session)

    monkeypatch.setattr(cli_main.host_launcher, "launch_host_and_connect", fake_launch_host_and_connect)
    monkeypatch.setattr(
        cli_main.host_launcher,
        "wait_for_self_host_termination",
        fake_wait_for_self_host_termination,
    )
    monkeypatch.setattr(
        cli_main.host_launcher,
        "shutdown_self_host_runtime",
        fake_shutdown_self_host_runtime,
    )

    exit_code = _invoke_cli(
        (
            "Host=self",
            "Port=7911",
            "Name=Self Hosted Room",
            "Version=4961",
            "name=YugiAI",
            "DeckFile=decks/contract-test.ydk",
        )
    )

    assert exit_code == 130
    assert disconnect_calls == ["disconnect"]
    assert len(shutdown_calls) == 1
