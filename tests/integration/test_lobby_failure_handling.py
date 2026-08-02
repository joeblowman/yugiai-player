from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable

import pytest

from engine.binding import EngineBinding
from models.candidate_action import CandidateAction
from models.duel_session import DuelSession
from models.game_context import GameContext
from models.lobby_session import LobbyStatus
from models.room_connection_info import RoomConnectionInfo
from models.types import DuelStatus, RoomInfo, Seat
from protocol.client import PlayerChange, ProtocolClientError, ProtocolMessage, StocMessage
from protocol.session import ProtocolSession

_COMPLETION_DEADLINE_SECONDS = 0.5


class _UnusedBackend:
    def query_legal_actions(self, context: GameContext) -> tuple[CandidateAction, ...]:
        del context
        return ()

    def submit_action(self, action: CandidateAction, context: GameContext) -> GameContext | None:
        del action
        return context

    def fork_context(self, context: GameContext) -> GameContext:
        return context


class _FailingLobbyClient:
    def __init__(
        self,
        failure: Exception,
        *,
        duel_session: DuelSession,
        disconnect_after_join: bool = False,
    ) -> None:
        self.failure = failure
        self.duel_session = duel_session
        self.disconnect_after_join = disconnect_after_join
        self.is_connected = False
        self.close_calls = 0

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info
        self.is_connected = True
        if self.disconnect_after_join:
            self.duel_session.lobby_session.transition_status(LobbyStatus.JOINED)
        raise self.failure

    def close(self) -> None:
        self.close_calls += 1
        self.is_connected = False


def _duel_session() -> DuelSession:
    return DuelSession(
        session_id="lobby-failure-test",
        room_info=RoomInfo(host="127.0.0.1", port=7911, room_name="test-room"),
        seat=Seat.PLAYER_1,
    )


def _protocol_session(client: _FailingLobbyClient, duel_session: DuelSession) -> ProtocolSession:
    return ProtocolSession(
        client=client,  # type: ignore[arg-type]
        engine=EngineBinding(backend=_UnusedBackend()),
        duel_session=duel_session,
    )


def _run_without_hanging(operation: Callable[[], None]) -> None:
    failures: queue.Queue[BaseException] = queue.Queue(maxsize=1)

    def run() -> None:
        try:
            operation()
        except BaseException as error:
            failures.put(error)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(_COMPLETION_DEADLINE_SECONDS)

    assert not worker.is_alive(), "lobby failure handling did not return before the deadline"
    if not failures.empty():
        error = failures.get_nowait()
        pytest.fail(f"lobby failure raised an unhandled {type(error).__name__}: {error}")


def _assert_clean_abort(
    duel_session: DuelSession,
    client: _FailingLobbyClient,
    *,
    reason_terms: tuple[str, ...],
) -> None:
    lobby = duel_session.lobby_session
    assert duel_session.status is DuelStatus.ABORTED
    assert lobby.lobby_status is LobbyStatus.ABORTED
    assert lobby.failure_reason is not None
    normalized_reason = lobby.failure_reason.strip().lower()
    assert normalized_reason
    assert all(term in normalized_reason for term in reason_terms)
    assert client.close_calls == 1
    assert client.is_connected is False


@pytest.mark.parametrize(
    ("server_failure", "reason_terms"),
    [
        (ProtocolClientError("server rejected join: room full"), ("room", "full")),
        (ProtocolClientError("server rejected join: room not found"), ("room", "not found")),
        (ConnectionRefusedError("connection refused"), ("connection", "refused")),
        (TimeoutError("connection timed out"), ("connection", "timed out")),
    ],
    ids=["room-full", "room-not-found", "connection-refused", "connection-timeout"],
)
def test_rejected_room_join_aborts_and_closes_transport(
    server_failure: ProtocolClientError,
    reason_terms: tuple[str, ...],
) -> None:
    duel_session = _duel_session()
    client = _FailingLobbyClient(server_failure, duel_session=duel_session)
    session = _protocol_session(client, duel_session)

    _run_without_hanging(session.connect)

    _assert_clean_abort(duel_session, client, reason_terms=reason_terms)


def test_disconnect_after_join_before_duel_start_aborts_and_closes_transport() -> None:
    duel_session = _duel_session()
    client = _FailingLobbyClient(
        ProtocolClientError("connection closed while awaiting duel start"),
        duel_session=duel_session,
        disconnect_after_join=True,
    )
    session = _protocol_session(client, duel_session)

    _run_without_hanging(session.connect)

    _assert_clean_abort(duel_session, client, reason_terms=("connection", "closed"))


class _ScriptedLobbyClient:
    def __init__(
        self,
        messages: list[ProtocolMessage],
        *,
        receive_failure: Exception | None = None,
        close_failure: Exception | None = None,
    ) -> None:
        self.messages = iter(messages)
        self.receive_failure = receive_failure
        self.close_failure = close_failure
        self.close_calls = 0
        self.is_connected = False

    def join_room(self, room_info: RoomInfo | None = None) -> None:
        del room_info
        self.is_connected = True

    def receive_message(self) -> ProtocolMessage:
        try:
            return next(self.messages)
        except StopIteration:
            if self.receive_failure is not None:
                raise self.receive_failure from None
            raise

    def send_hs_ready(self) -> None:
        pass

    def close(self) -> None:
        self.close_calls += 1
        self.is_connected = False
        if self.close_failure is not None:
            raise self.close_failure


def _scripted_protocol_session(
    messages: list[ProtocolMessage],
    *,
    receive_failure: Exception | None = None,
    close_failure: Exception | None = None,
) -> tuple[ProtocolSession, DuelSession, _ScriptedLobbyClient]:
    duel_session = _duel_session()
    client = _ScriptedLobbyClient(
        messages, receive_failure=receive_failure, close_failure=close_failure
    )
    session = ProtocolSession(
        client=client,  # type: ignore[arg-type]
        engine=EngineBinding(backend=_UnusedBackend()),
        duel_session=duel_session,
    )
    return session, duel_session, client


@pytest.mark.parametrize(
    ("terminal_message", "reason_terms"),
    [
        (ProtocolMessage(StocMessage.LeaveGame, b""), ("room", "closed")),
        (
            ProtocolMessage(StocMessage.HsPlayerChange, bytes((1 << 4 | PlayerChange.Leave,))),
            ("own", "seat", "removed"),
        ),
        (
            ProtocolMessage(StocMessage.ErrorMsg, bytes((1, 2, 0, 0, 0))),
            ("server", "rejected", "refused"),
        ),
    ],
    ids=["room-close", "own-seat-removal", "server-refusal"],
)
def test_lobby_terminal_message_aborts_and_closes_transport(
    terminal_message: ProtocolMessage, reason_terms: tuple[str, ...]
) -> None:
    assignment = ProtocolMessage(StocMessage.TypeChange, b"\x01")
    session, duel_session, client = _scripted_protocol_session([assignment, terminal_message])

    _run_without_hanging(session.connect)

    _assert_clean_abort(duel_session, client, reason_terms=reason_terms)  # type: ignore[arg-type]


def test_eof_after_ready_preserves_reason_when_transport_close_fails() -> None:
    assignment = ProtocolMessage(StocMessage.TypeChange, b"\x01")
    session, duel_session, client = _scripted_protocol_session(
        [assignment],
        receive_failure=ProtocolClientError("connection closed while reading packet"),
        close_failure=OSError("close failed"),
    )

    _run_without_hanging(session.connect)

    assert duel_session.status is DuelStatus.ABORTED
    assert duel_session.lobby_session.lobby_status is LobbyStatus.ABORTED
    assert duel_session.lobby_session.failure_reason == "connection closed while reading packet"
    assert client.close_calls == 1
    session.handle_disconnect(ProtocolClientError("later disconnect callback"))
    assert client.close_calls == 1
    assert duel_session.lobby_session.failure_reason == "connection closed while reading packet"


def test_lobby_lifecycle_logs_once_without_connection_secrets(caplog) -> None:
    assignment = ProtocolMessage(StocMessage.TypeChange, b"\x01")
    duel_start = ProtocolMessage(StocMessage.DuelStart, b"")
    session, duel_session, _client = _scripted_protocol_session(
        [assignment, assignment, duel_start]
    )
    duel_session.room_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=7911,
        room_password="do-not-log-room-password",
        protocol_version=0x1361,
        display_name="Logging Test AI",
        deck_selection="do-not-log-deck.ydk",
    )  # type: ignore[assignment]

    with caplog.at_level(logging.INFO, logger="protocol.session"):
        session.connect()

    assert caplog.text.count("lobby connection starting") == 1
    assert caplog.text.count("lobby connection established") == 1
    assert caplog.text.count("lobby joined session=lobby-failure-test seat=1 host=False") == 1
    assert caplog.text.count("automatic lobby ready sent") == 1
    assert caplog.text.count("awaiting duel start") == 1
    assert caplog.text.count("duel-start handoff completed") == 1
    assert "status=ACTIVE" in caplog.text
    assert "do-not-log-room-password" not in caplog.text
    assert "do-not-log-deck.ydk" not in caplog.text


def test_lobby_abort_logs_failure_reason_once_and_redacts_room_password(caplog) -> None:
    password = "do-not-log-room-password"
    session, duel_session, client = _scripted_protocol_session(
        [], receive_failure=ProtocolClientError(f"connection rejected for {password}")
    )
    duel_session.room_info = RoomConnectionInfo(
        host="127.0.0.1",
        port=7911,
        room_password=password,
        protocol_version=0x1361,
        display_name="Logging Test AI",
        deck_selection="do-not-log-deck.ydk",
    )  # type: ignore[assignment]

    with caplog.at_level(logging.INFO, logger="protocol.session"):
        session.connect()
        session.handle_disconnect(ProtocolClientError("later cleanup callback"))

    assert client.close_calls == 1
    assert caplog.text.count("lobby aborted") == 1
    assert "failure_reason=connection rejected for [REDACTED]" in caplog.text
    assert password not in caplog.text
    assert "do-not-log-deck.ydk" not in caplog.text
