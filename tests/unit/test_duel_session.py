from __future__ import annotations

import pytest

from models.duel_session import DuelSession
from models.lobby_session import LobbyStatus
from models.types import DuelStatus, RoomInfo, Seat


def _make_session() -> DuelSession:
    return DuelSession(
        session_id="session-001",
        room_info=RoomInfo(host="127.0.0.1", port=7911),
        seat=Seat.PLAYER_1,
    )


def test_connecting_duel_is_refined_by_a_lobby_session() -> None:
    session = _make_session()

    assert session.status is DuelStatus.CONNECTING
    assert session.lobby_session.lobby_status is LobbyStatus.CONNECTING


def test_duel_rejects_activation_before_lobby_awaits_start() -> None:
    session = _make_session()

    with pytest.raises(ValueError, match="lobby must be awaiting start"):
        session.activate()

    assert session.status is DuelStatus.CONNECTING


def test_awaiting_start_lobby_hands_off_to_active_duel() -> None:
    session = _make_session()
    for status in (LobbyStatus.JOINED, LobbyStatus.READY, LobbyStatus.AWAITING_START):
        session.lobby_session.transition_status(status)

    session.activate()

    assert session.status is DuelStatus.ACTIVE
    assert session.lobby_session.lobby_status is LobbyStatus.AWAITING_START


def test_aborting_connecting_duel_aborts_nonterminal_lobby() -> None:
    session = _make_session()
    session.lobby_session.transition_status(LobbyStatus.JOINED)

    session.transition_status(DuelStatus.ABORTED)

    assert session.status is DuelStatus.ABORTED
    assert session.lobby_session.lobby_status is LobbyStatus.ABORTED
    assert session.lobby_session.failure_reason == "duel session aborted before duel start"


def test_aborted_lobby_reason_is_preserved_when_duel_aborts() -> None:
    session = _make_session()
    session.lobby_session.abort("room closed")

    session.transition_status(DuelStatus.ABORTED)

    assert session.status is DuelStatus.ABORTED
    assert session.lobby_session.failure_reason == "room closed"
