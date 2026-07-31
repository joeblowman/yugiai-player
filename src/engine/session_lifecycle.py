from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from models.duel_session import DuelSession
from models.types import DuelStatus


@dataclass(slots=True)
class SessionLifecycle:
    duel_session: DuelSession

    def connect(self) -> None:
        self.duel_session.transition_status(DuelStatus.ACTIVE)

    def end(self, next_status: DuelStatus, ended_at: datetime | None = None) -> None:
        self.duel_session.transition_status(next_status, ended_at=ended_at)

    def abort(self, ended_at: datetime | None = None) -> None:
        self.duel_session.transition_status(DuelStatus.ABORTED, ended_at=ended_at)
