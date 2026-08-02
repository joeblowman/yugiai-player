from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path

from models.scoring_profile import ScoringProfile

_RUNTIME_DIR_ENV = "YUGIAI_RUNTIME_DIR"
_OUTPUT_DIR_ENV = "YUGIAI_OUTPUT_DIR"


def is_packaged_runtime(environ: dict[str, str] | None = None) -> bool:
    source = os.environ if environ is None else environ
    return bool(source.get(_RUNTIME_DIR_ENV) or source.get(_OUTPUT_DIR_ENV))


def resolve_runtime_dir(environ: dict[str, str] | None = None) -> Path:
    source = os.environ if environ is None else environ
    runtime_override = source.get(_RUNTIME_DIR_ENV)
    if runtime_override:
        return Path(runtime_override).expanduser().resolve()
    return Path.cwd().resolve()


def resolve_output_dir(environ: dict[str, str] | None = None) -> Path:
    source = os.environ if environ is None else environ
    output_override = source.get(_OUTPUT_DIR_ENV)
    if output_override:
        return Path(output_override).expanduser().resolve()
    return resolve_runtime_dir(source) / ".output"


@dataclass(slots=True)
class AppConfig:
    room_host: str = "127.0.0.1"
    room_port: int = 7911
    room_password: str | None = None
    turn_time_budget_seconds: float = 5.0
    socket_timeout_seconds: float = 10.0
    log_level: str = "INFO"
    scoring_profile: ScoringProfile | None = None

    @classmethod
    def from_env(cls, environ: dict[str, str] | None = None) -> AppConfig:
        source = os.environ if environ is None else environ
        defaults = cls()
        scoring_profile_value = source.get("YUGIAI_SCORING_PROFILE")
        scoring_profile = None
        if scoring_profile_value:
            try:
                payload = json.loads(scoring_profile_value)
            except json.JSONDecodeError as error:
                raise ValueError("YUGIAI_SCORING_PROFILE must be valid JSON") from error
            scoring_profile = ScoringProfile.from_dict(payload)

        return cls(
            room_host=source.get("YUGIAI_ROOM_HOST", defaults.room_host),
            room_port=int(source.get("YUGIAI_ROOM_PORT", str(defaults.room_port))),
            room_password=source.get("YUGIAI_ROOM_PASSWORD"),
            turn_time_budget_seconds=float(
                source.get("YUGIAI_TURN_TIME_BUDGET_SECONDS", str(defaults.turn_time_budget_seconds))
            ),
            socket_timeout_seconds=float(
                source.get("YUGIAI_SOCKET_TIMEOUT_SECONDS", str(defaults.socket_timeout_seconds))
            ),
            log_level=source.get("YUGIAI_LOG_LEVEL", defaults.log_level),
            scoring_profile=scoring_profile,
        )

