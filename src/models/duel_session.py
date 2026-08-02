from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from models.lobby_session import LobbySession, LobbyStatus
from models.types import DuelPhase, DuelStatus, LifeTotals, RoomInfo, Seat, TurnOwner, utc_now


@dataclass(slots=True)
class DuelSession:
    session_id: str
    room_info: RoomInfo
    seat: Seat
    phase: DuelPhase = DuelPhase.DRAW
    turn_owner: TurnOwner = TurnOwner.SELF
    life_points: LifeTotals = field(default_factory=lambda: LifeTotals(8000, 8000))
    status: DuelStatus = DuelStatus.CONNECTING
    started_at: datetime = field(default_factory=utc_now)
    ended_at: datetime | None = None
    lobby_session: LobbySession = field(default_factory=LobbySession)

    def transition_status(self, next_status: DuelStatus, ended_at: datetime | None = None) -> None:
        if next_status == self.status:
            return

        if (
            self.status is DuelStatus.CONNECTING
            and next_status is DuelStatus.ACTIVE
            and self.lobby_session.lobby_status is not LobbyStatus.AWAITING_START
        ):
            raise ValueError("lobby must be awaiting start before activating duel session")

        allowed_transitions = {
            DuelStatus.CONNECTING: {DuelStatus.ACTIVE, DuelStatus.ABORTED},
            DuelStatus.ACTIVE: {
                DuelStatus.ENDED_WIN,
                DuelStatus.ENDED_LOSS,
                DuelStatus.ENDED_DRAW,
                DuelStatus.ABORTED,
            },
            DuelStatus.ENDED_WIN: set(),
            DuelStatus.ENDED_LOSS: set(),
            DuelStatus.ENDED_DRAW: set(),
            DuelStatus.ABORTED: set(),
        }
        if next_status not in allowed_transitions[self.status]:
            raise ValueError(f"invalid duel status transition: {self.status} -> {next_status}")

        if self.status is DuelStatus.CONNECTING and next_status is DuelStatus.ABORTED:
            if self.lobby_session.lobby_status in {
                LobbyStatus.CONNECTING,
                LobbyStatus.JOINED,
                LobbyStatus.READY,
                LobbyStatus.AWAITING_START,
            }:
                self.lobby_session.abort("duel session aborted before duel start")

        self.status = next_status
        if next_status in {
            DuelStatus.ENDED_WIN,
            DuelStatus.ENDED_LOSS,
            DuelStatus.ENDED_DRAW,
            DuelStatus.ABORTED,
        }:
            self.ended_at = ended_at or utc_now()

    def activate(self) -> None:
        self.transition_status(DuelStatus.ACTIVE)

    def end(self, next_status: DuelStatus, ended_at: datetime | None = None) -> None:
        self.transition_status(next_status, ended_at=ended_at)
