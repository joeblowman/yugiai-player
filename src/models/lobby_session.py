from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class LobbyStatus(StrEnum):
    CONNECTING = "CONNECTING"
    JOINED = "JOINED"
    READY = "READY"
    AWAITING_START = "AWAITING_START"
    ABORTED = "ABORTED"


_ALLOWED_TRANSITIONS: dict[LobbyStatus, frozenset[LobbyStatus]] = {
    LobbyStatus.CONNECTING: frozenset({LobbyStatus.JOINED, LobbyStatus.ABORTED}),
    LobbyStatus.JOINED: frozenset({LobbyStatus.READY, LobbyStatus.ABORTED}),
    LobbyStatus.READY: frozenset({LobbyStatus.AWAITING_START, LobbyStatus.ABORTED}),
    LobbyStatus.AWAITING_START: frozenset({LobbyStatus.ABORTED}),
    LobbyStatus.ABORTED: frozenset(),
}


@dataclass(slots=True)
class LobbySession:
    lobby_status: LobbyStatus = LobbyStatus.CONNECTING
    seat: int | None = None
    is_host: bool = False
    failure_reason: str | None = None

    def transition_status(
        self,
        next_status: LobbyStatus,
        *,
        failure_reason: str | None = None,
    ) -> None:
        if next_status == self.lobby_status:
            return

        if next_status not in _ALLOWED_TRANSITIONS[self.lobby_status]:
            raise ValueError(
                f"invalid lobby status transition: {self.lobby_status} -> {next_status}"
            )

        if next_status is LobbyStatus.ABORTED:
            normalized_reason = failure_reason.strip() if failure_reason is not None else ""
            if not normalized_reason:
                raise ValueError("failure_reason is required when aborting a lobby session")
            self.failure_reason = normalized_reason

        self.lobby_status = next_status

    def update_assignment(self, seat: int, *, is_host: bool) -> None:
        self.seat = seat
        self.is_host = is_host

    def abort(self, failure_reason: str) -> None:
        self.transition_status(LobbyStatus.ABORTED, failure_reason=failure_reason)
