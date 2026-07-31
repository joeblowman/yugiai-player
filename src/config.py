from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(slots=True)
class AppConfig:
    room_host: str = "127.0.0.1"
    room_port: int = 7911
    room_password: str | None = None
    turn_time_budget_seconds: float = 5.0
    socket_timeout_seconds: float = 10.0
    log_level: str = "INFO"

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> AppConfig:
        source = os.environ if environ is None else environ
        return cls(
            room_host=source.get("YUGIAI_ROOM_HOST", cls.room_host),
            room_port=int(source.get("YUGIAI_ROOM_PORT", str(cls.room_port))),
            room_password=source.get("YUGIAI_ROOM_PASSWORD"),
            turn_time_budget_seconds=float(
                source.get("YUGIAI_TURN_TIME_BUDGET_SECONDS", str(cls.turn_time_budget_seconds))
            ),
            socket_timeout_seconds=float(
                source.get("YUGIAI_SOCKET_TIMEOUT_SECONDS", str(cls.socket_timeout_seconds))
            ),
            log_level=source.get("YUGIAI_LOG_LEVEL", cls.log_level),
        )

