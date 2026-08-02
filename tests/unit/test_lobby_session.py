from __future__ import annotations

import pytest

from models.lobby_session import LobbySession, LobbyStatus


def test_lobby_session_progresses_forward_and_records_assignment() -> None:
    session = LobbySession()

    session.update_assignment(seat=2, is_host=True)
    for status in (LobbyStatus.JOINED, LobbyStatus.READY, LobbyStatus.AWAITING_START):
        session.transition_status(status)

    assert session.lobby_status is LobbyStatus.AWAITING_START
    assert session.seat == 2
    assert session.is_host is True
    assert session.failure_reason is None


def test_lobby_session_rejects_skipped_backward_and_terminal_transitions() -> None:
    session = LobbySession()

    with pytest.raises(ValueError, match="invalid lobby status transition"):
        session.transition_status(LobbyStatus.READY)

    session.transition_status(LobbyStatus.JOINED)
    with pytest.raises(ValueError, match="invalid lobby status transition"):
        session.transition_status(LobbyStatus.CONNECTING)

    session.transition_status(LobbyStatus.READY)
    session.transition_status(LobbyStatus.AWAITING_START)


def test_lobby_session_abort_requires_a_useful_reason_and_is_terminal() -> None:
    session = LobbySession()

    with pytest.raises(ValueError, match="failure_reason is required"):
        session.transition_status(LobbyStatus.ABORTED, failure_reason="  ")

    session.abort("connection lost")

    assert session.lobby_status is LobbyStatus.ABORTED
    assert session.failure_reason == "connection lost"
    with pytest.raises(ValueError, match="invalid lobby status transition"):
        session.transition_status(LobbyStatus.JOINED)
